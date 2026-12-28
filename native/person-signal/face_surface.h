// CPU rasterizer for the measured 3D speech surface. Inputs are short-lived
// read-only views. All writable memory belongs to the output frame.
#include <algorithm>
#include "mouth.h"

namespace zero_face {
constexpr int NX=17, NY=9, N=16, SIZE=224, COUNT=NX*NY;
constexpr int STRIDE=1+5*COUNT;
using Pixel = unsigned char;
struct Point { float x,y; };
struct Colour { float v[3]; };
struct Camera {
    const float* m;
    float scale, offset;
    Point project(float x,float y,float z) const {
        return {offset+scale*(m[0]+x*m[2]+y*m[3]+z*m[4]),
                scale*(m[1]+x*m[5]+y*m[6]+z*m[7])};
    }
};
inline float limit(float v,float lo,float hi){
    return v<lo?lo:(v>hi?hi:v);
}
inline float smooth(float v){
    v=limit(v,0.f,1.f);
    return v*v*(3-2*v);
}
inline Pixel channel(float x){
    return (Pixel)limit(x+.5f,0.f,255.f);
}
inline Colour read(const Pixel* src,int w,int h,float x,float y){
    x=limit(x,0.f,w-1.001f);
    y=limit(y,0.f,h-1.001f);
    int i=(int)x, j=(int)y;
    const Pixel* p=src+(j*w+i)*4;
    float a=x-i, b=y-j;
    Colour out;
    for(int c=0;c<3;c++)
        out.v[c]=(1-b)*((1-a)*p[c]+a*p[4+c])+b*((1-a)*p[w*4+c]+a*p[w*4+4+c]);
    return out;
}
struct Layer {
    float weight;
    const Pixel* texture;
    const float* verts;
    float light[2][2][3];
};
struct Surface {
    int w,h,n;
    Pixel* out;
    const Pixel* frame;
    Camera cam;
    Layer layers[N];
    Point pos[COUNT];
    float alpha[COUNT];

    // These ports stage a complete speech mesh. The renderer touches the
    // output pixels only after the ZMath projection succeeds.
    static int read_weight(void* state,int64_t index,double* value){
        const Surface& s=*static_cast<Surface*>(state);
        if(index<0 || index>=s.n)return 0;
        *value=s.layers[index].weight;
        return 1;
    }
    static int use_weight(void* state,int64_t index,double value,int64_t* ok){
        Surface& s=*static_cast<Surface*>(state);
        if(index<0 || index>=s.n || !(value>0 && value<=1))return 0;
        s.layers[index].weight=float(value);
        *ok=1;
        return 1;
    }
    static int read_coord(void* state,int64_t index,int64_t offset,double* value){
        const Surface& s=*static_cast<Surface*>(state);
        // Position zero is jaw travel, immediately before vertex zero.
        if(index<0 || index>=s.n || offset<0 || offset>=STRIDE)return 0;
        *value=s.layers[index].verts[offset-1];
        return std::fabs(*value)<=4096;
    }
    static int set_point(void* state,int64_t index,double x,double y,double opacity,int64_t* ok){
        Surface& s=*static_cast<Surface*>(state);
        if(index<0 || index>=COUNT || std::fabs(x)>1000000 || std::fabs(y)>1000000 ||
           !(opacity>=0 && opacity<=1))return 0;
        s.pos[index]={float(x),float(y)};
        s.alpha[index]=float(opacity);
        *ok=1;
        return 1;
    }

    // Rotate the lower face about the hinge behind the cheeks. Fade at the
    // ears and below the chin, retaining the photographed jawline and neck.
    void mandible(float travel){
        const float* r=cam.m;
        if(std::fabs(travel)<.1f)return;
        Point centre=cam.project(0,88,14);
        float x0=cam.offset+cam.scale*r[0],y0=cam.scale*r[1];
        float inv=1.f/(cam.scale*(r[2]*r[6]-r[3]*r[5]));
        int radius=(int)(195*cam.scale);
        for(int y=std::max(0,(int)centre.y-radius);y<std::min(h,(int)centre.y+radius);y++){
            for(int x=std::max(0,(int)centre.x-radius);x<std::min(w,(int)centre.x+radius);x++){
                float u=((x-x0)*r[6]-(y-y0)*r[3])*inv;
                float v=((y-y0)*r[2]-(x-x0)*r[5])*inv;
                if(v<32||v>=204||std::fabs(u)>150)continue;
                float hinge=smooth((v-32)*.0145f)*smooth((204-v)*.016f);
                float z=limit(.0028f*u*u+.37f*(v-48),0.f,49.f);
                float across=std::fabs(u-z*r[4]);
                float pull=travel*hinge*smooth((150-across)*.011f);
                if(std::fabs(pull)<.025f)continue;
                float depth=pull*(.1f+.0018f*(v-45.f));
                Colour px=read(frame,w,h,x-cam.scale*(r[3]*pull+r[4]*depth),
                                           y-cam.scale*(r[6]*pull+r[7]*depth));
                Pixel* target=out+(y*w+x)*4;
                for(int c=0;c<3;c++)target[c]=channel(px.v[c]);
            }
        }
    }
    void light(Layer& layer) {
        // Match the colour of the cheeks on each side of the mouth. Skin
        // samples never come from the teeth or from the old lip opening.
        for(int sx=0;sx<2;sx++)for(int sy=0;sy<2;sy++){
            float sums[3]={};
            for(int k=0;k<2;k++){
                int j=(sx?15:1)*NY+(sy?5:1)+k;
                const float* uv=layer.verts+5*j;
                Point p=pos[j];
                for(int i=-4;i<=4;i+=2){
                    Colour bg=read(out,w,h,p.x,p.y+cam.scale*i);
                    Colour fg=read(layer.texture,SIZE,SIZE,uv[3],uv[4]+i);
                    for(int c=0;c<3;c++)sums[c]+=bg.v[c]-fg.v[c];
                }
            }
            for(int c=0;c<3;c++)layer.light[sx][sy][c]=limit(.085f*sums[c],-42,42);
        }
    }
    void triangle(int ia,int ib,int ic){
        Point a=pos[ia],b=pos[ib],c=pos[ic];
        float bx=b.x-a.x, by=b.y-a.y, cx=c.x-a.x,cy=c.y-a.y;
        float det=bx*cy-cx*by;
        if(std::fabs(det)<.0001f)return;
        float inv=1.f/det;
        int left=std::max(0,(int)std::ceil(std::min({a.x,b.x,c.x})));
        int top=std::max(0,(int)std::ceil(std::min({a.y,b.y,c.y})));
        int right=std::min(w-1,(int)std::max({a.x,b.x,c.x}));
        int bottom=std::min(h-1,(int)std::max({a.y,b.y,c.y}));
        for(int y=top;y<=bottom;y++)for(int x=left;x<=right;x++){
            float s=((x-a.x)*cy-(y-a.y)*cx)*inv;
            float t=((y-a.y)*bx-(x-a.x)*by)*inv;
            float r=1-s-t;
            if(std::min({r,s,t})<-.00005f)continue;
            float blend=smooth(alpha[ia]*r+alpha[ib]*s+alpha[ic]*t);
            if(blend<.002f)continue;
            float u=limit((r*(ia/NY)+s*(ib/NY)+t*(ic/NY)-1)/14,0,1);
            float v=limit((r*(ia%NY)+s*(ib%NY)+t*(ic%NY)-1)/5,0,1);
            Colour col={};
            for(int l=0;l<n;l++){
                const Layer& layer=layers[l];
                const float* pa=layer.verts+5*ia;
                const float* pb=layer.verts+5*ib;
                const float* pc=layer.verts+5*ic;
                Colour fg=read(layer.texture,SIZE,SIZE,r*pa[3]+s*pb[3]+t*pc[3],r*pa[4]+s*pb[4]+t*pc[4]);
                const auto& z=layer.light;
                for(int j=0;j<3;j++){
                    float correction=(1-u)*(z[0][0][j]*(1-v)+z[0][1][j]*v)+u*(z[1][0][j]*(1-v)+z[1][1][j]*v);
                    col.v[j]+=layer.weight*(fg.v[j]+correction);
                }
            }
            Pixel* pixel=out+(y*w+x)*4;
            for(int j=0;j<3;j++)pixel[j]=channel(pixel[j]+blend*(col.v[j]-pixel[j]));
        }
    }
    bool draw(const Pixel* atlas,const float* rig,const float* weights,float target){
        float sum=0;
        n=0;
        for(int i=0;i<N;i++){
            if(!std::isfinite(weights[i])||weights[i]<0||weights[i]>1.001f)return false;
            if(weights[i]<.001f)continue;
            Layer& layer=layers[n++];
            layer.weight=weights[i];sum+=weights[i];
            layer.texture=atlas+i*SIZE*SIZE*4;
            layer.verts=rig+i*STRIDE+1;
            // UVs stay in the native texture sampler. Reject bad input
            // before converting texture positions to integer offsets.
            for(int j=0;j<COUNT;j++){
                const float* v=layer.verts+5*j;
                if(!(std::fabs(v[3])<=4096 && std::fabs(v[4])<=4096))return false;
            }
        }
        static_assert(NX==17 && NY==9 && N==16,"Check the speech grid in mouth.zm");
        const float* m=cam.m;
        const zmi_mouth_ports ports={this,read_weight,use_weight,read_coord,set_point};
        const zmh_result mesh=zmh_mouth_compose(&ports,n,sum,target,cam.scale,cam.offset,
                                                 m[0],m[1],m[2],m[3],m[4],m[5],m[6],m[7],m[8]);
        if(mesh.error)return false;
        mandible(float(mesh.real));
        for(int l=0;l<n;l++)light(layers[l]);
        for(int x=0;x<NX-1;x++)for(int y=0;y<NY-1;y++){
            int i=x*NY+y;
            triangle(i,i+NY,i+1);
            triangle(i+1,i+NY,i+NY+1);
        }
        return true;
    }
};
}

EXPORT int zero_face_surface(unsigned char* dst,const unsigned char* src,int w,int h,
 const unsigned char* atlas,size_t bytes,const float* geometry,size_t length,
 const float* camera,const float* weights,float jaw) {
    using namespace zero_face;
    if(!dst||!src||!atlas||!geometry||!camera||!weights||
        bytes!=N*SIZE*SIZE*4||length!=N*STRIDE)return 0;
    if(!(w==1056 && h==792) && !(w==960 && h==540))return 0;
    for(int i=0;i<9;i++)if(!std::isfinite(camera[i])||std::fabs(camera[i])>1200)return 0;
    if(camera[2]*camera[6]-camera[3]*camera[5]<.4f||!std::isfinite(jaw)||jaw>25)return 0;
    Surface s={};
    s.w=w;s.h=h;s.out=dst;s.frame=src;
    s.cam={camera,w==1056?1.f:652.f/1056.f,w==1056?0.f:158.f};
    return s.draw(atlas,geometry,weights,jaw)?1:0;
}
