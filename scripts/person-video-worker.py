"""Local MuseTalk 1.5 audio-driven mouth synthesis for tracked performance video.

Models are loaded once from the user's media drive. Stdout carries small timed mouth
patches. Qt draws each on the matching frame of the actual video.
"""
import argparse
import base64
import io
import json
import math
from pathlib import Path
import sys
import time
import wave

def send(packet):
    print(json.dumps(packet,separators=(',',':')),flush=True)

if __name__=='__main__':
    send({'loading':'Opening the local video runtime'})

import numpy as np
from PIL import Image
import torch
from diffusers import AutoencoderKL, AutoencoderTiny, UNet2DConditionModel
from transformers import WhisperFeatureExtractor, WhisperModel


PATCH = (47, 142, 209, 233)


def mono_audio(path):
    with wave.open(str(path)) as wav:
        rate, channels, width = wav.getframerate(), wav.getnchannels(), wav.getsampwidth()
        if width!=2 or not 8000<=rate<=96000 or channels not in (1,2) or wav.getnframes()>rate*120:
            raise ValueError('Expected a local mono/stereo PCM speech phrase.')
        raw = np.frombuffer(wav.readframes(wav.getnframes()),dtype='<i2').astype('float32').reshape(-1,channels).mean(axis=1)/32768
    if rate!=16000 and len(raw):
        raw = np.interp(np.arange(round(len(raw)*16000/rate))*rate/16000,np.arange(len(raw)),raw).astype('float32')
    return raw


class VideoVoice:
    def __init__(self, models, library):
        if not torch.cuda.is_available():
            raise RuntimeError('MuseTalk needs a CUDA GPU for live calls. Performance video is available on the CPU.')
        self.device = torch.device('cuda')
        self.dtype = torch.float16
        torch.set_num_threads(2)
        self.library = Path(library)
        self.faces = {}
        with torch.device('meta'):
            self.unet = UNet2DConditionModel.from_config(json.loads((models/'unet/musetalk.json').read_text()))
        weights = torch.load(models/'unet/unet.pth',map_location='cpu',weights_only=True,mmap=True)
        self.unet.load_state_dict(weights,strict=True,assign=True)
        del weights
        self.unet.to(self.device,self.dtype).eval()
        send({'loading':'Loading the face and speech models'})
        self.vae = AutoencoderKL.from_pretrained(str(models/'vae'),local_files_only=True,torch_dtype=self.dtype).to(self.device).eval()
        self.extract = WhisperFeatureExtractor.from_pretrained(str(models/'whisper'),local_files_only=True)
        whisper = WhisperModel.from_pretrained(str(models/'whisper'),local_files_only=True,dtype=self.dtype)
        self.encoder = whisper.encoder.to(self.device).eval()
        del whisper
        self.scale = self.vae.config.scaling_factor
        self.fast = AutoencoderTiny.from_pretrained(str(models/'tiny-vae'),local_files_only=True,torch_dtype=self.dtype).to(self.device).eval() if (models/'tiny-vae'/'config.json').is_file() else None
        pos = torch.arange(50,dtype=torch.float32)[:,None]
        freq = torch.exp(torch.arange(0,384,2)*(-math.log(10000.)/384))
        self.pe = torch.stack((torch.sin(pos*freq),torch.cos(pos*freq)),dim=-1).flatten(1).to(self.device,self.dtype)
        self.zero = torch.zeros(1,device=self.device,dtype=torch.long)
        send({'loading':'Preparing the video references'})
        refs,_=self.prepare('idle')
        states=self.features(np.zeros(6400,dtype=np.float32))
        cond=states[:10].flatten(0,1)+self.pe
        latent=self.unet(refs[:1],self.zero,encoder_hidden_states=cond.unsqueeze(0)).sample
        if self.fast:
            self.fast.decode(latent)
        else:
            self.vae.decode(latent/self.scale)
        torch.cuda.synchronize()

    def prepare(self, key):
        if key in self.faces:
            return self.faces[key]
        if key not in ('idle','wave','one','dance','happy','sad','angry','mardy','two','three','four','five','thumbs','nod','shrug','clap','hello','thinking','speaking','clarify','goodbye'):
            raise ValueError('Unknown performance')
        meta = json.loads((self.library/(key+'.json')).read_text())
        with Image.open(self.library/(key+'-faces.jpg')) as image:
            rgb = np.array(image.convert('RGB')).astype('float32')/127.5-1
        tensor = torch.from_numpy(rgb).to(self.device,self.dtype).permute(2,0,1)
        latents = []
        for unmasked in tensor.split(256,dim=2):
            masked = unmasked.clone()
            masked[:,128:,:] = -1
            pair = torch.stack((masked,unmasked))
            encoded = self.vae.encode(pair).latent_dist.mode()*self.scale
            latents.append(encoded.flatten(0,1))
        self.faces[key] = torch.stack(latents),meta
        return self.faces[key]

    def features(self, wave_data):
        encoded = []
        for start in range(0,len(wave_data),480000):
            pcm = wave_data[start:start+480000]
            inputs = self.extract(pcm,sampling_rate=16000,return_tensors='pt').input_features.to(self.device,self.dtype)
            hidden = self.encoder(inputs,output_hidden_states=True).hidden_states
            encoded.append(torch.stack(hidden,dim=2)[0,:max(1,math.ceil(len(pcm)/320))])
        return torch.cat(encoded)

    @torch.inference_mode()
    def bake(self, sounds, output):
        """Small precomputed neural mouth shapes for smooth playback on CPU-only machines."""
        shapes=('rest','open','wide','round','teeth')
        prompts=[]
        for shape in shapes:
            pcm=mono_audio(sounds/(shape+'.wav'))
            states=self.features(pcm)
            energy=[float((frame*frame).mean()) for frame in np.array_split(pcm,max(1,len(pcm)//320)) if len(frame)]
            position=int(np.argmax(energy[:max(1,int(len(energy)*.73))]))
            prompts.append(states[[min(len(states)-1,max(0,position-4+i)) for i in range(10)]].flatten(0,1)+self.pe)
        for path in sorted(self.library.glob('*-faces.jpg')):
            role=path.name.removesuffix('-faces.jpg')
            target=output/(role+'-lips.webp')
            if target.exists():
                continue
            refs,meta=self.prepare(role)
            w,h=PATCH[2]-PATCH[0],PATCH[3]-PATCH[1]
            atlas=Image.new('RGB',(w*len(refs),h*len(shapes)))
            for i in range(len(refs)):
                features=torch.stack(prompts)
                latent=self.unet(refs[i:i+1].expand(len(shapes),-1,-1,-1),self.zero,encoder_hidden_states=features).sample
                pixels=((self.vae.decode(latent/self.scale).sample.clamp(-1,1)+1)*127.5).to(torch.uint8).permute(0,2,3,1).cpu().numpy()
                for j,img in enumerate(pixels):
                    atlas.paste(Image.fromarray(img).crop(PATCH),(i*w,j*h))
            atlas.save(target,quality=91,method=5)
            send({'baked':role,'reference_frames':len(refs)})

    @torch.inference_mode()
    def generate(self, file, key, source_start, fps, batch):
        pcm = mono_audio(file)
        if not len(pcm):
            return
        ref, meta = self.prepare(key)
        states = self.features(pcm)
        duration = len(pcm)/16000
        n = math.ceil(duration*fps)
        for start in range(0,n,batch):
            sample = range(start,min(n,start+batch))
            at = [i/fps for i in sample]
            indices = [min(range(len(meta['keys'])), key=lambda j:abs(meta['keys'][j]-((source_start+t)*meta['fps']%len(meta['frames'])))) for t in at]
            windows = torch.tensor([[min(len(states)-1,max(0,math.floor(t*50)-4+j)) for j in range(10)] for t in at],device=self.device)
            features = states[windows].flatten(1,2) + self.pe
            latent = self.unet(ref[indices],self.zero,encoder_hidden_states=features).sample
            decoded = self.fast.decode(latent) if self.fast else self.vae.decode(latent/self.scale)
            predicted = decoded.sample.clamp(-1,1)
            rgb = ((predicted+1)*127.5).to(torch.uint8).permute(0,2,3,1).cpu().numpy()
            for t, frame in zip(at,rgb):
                mouth = Image.fromarray(frame).crop(PATCH)
                stream = io.BytesIO()
                mouth.save(stream,format='JPEG',quality=88)
                yield t,stream.getvalue()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('models',type=Path)
    parser.add_argument('video_library',type=Path)
    parser.add_argument('--sample',type=Path)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--bake',type=Path,help='Directory containing the five vowel/consonant recordings')
    parser.add_argument('--fps',type=int,default=15)
    parser.add_argument('--batch',type=int,default=4)
    args=parser.parse_args()
    start=time.monotonic()
    send({'loading':'Loading MuseTalk onto the GPU'})
    with torch.inference_mode():
        engine=VideoVoice(args.models,args.video_library)
        send({'ready':True,'warm_seconds':round(time.monotonic()-start,3)})
        if args.bake:
            engine.bake(args.bake,args.output or args.video_library)
            return
        if args.sample:
            args.output.mkdir(parents=True,exist_ok=True)
            first=None; start=time.monotonic(); count=0
            for t,img in engine.generate(args.sample,'idle',0,args.fps,args.batch):
                if first is None:first=time.monotonic()-start
                (args.output/f'{count:05}.jpg').write_bytes(img);count+=1
            elapsed=time.monotonic()-start
            send(dict(frames=count,seconds=elapsed,fps=count/elapsed,first=first,vram_mb=torch.cuda.max_memory_allocated()//1024**2))
            return
        for line in sys.stdin.buffer:
            request=json.loads(line)
            job=request['id']
            try:
                for t,img in engine.generate(Path(request['wave']),request['clip'],float(request['at']),
                                            max(8,min(25,int(request.get('fps',15)))),args.batch):
                    send({'id':job,'t':round(t,4),'jpeg':base64.b64encode(img).decode('ascii')})
            except Exception as exc:
                send({'id':job,'error':str(exc)})
            else:
                send({'id':job,'done':True})


if __name__=='__main__':
    main()
