"""Pinned on-disk ranges of the optional Fit 3 IQ3_S release.

The installer hashes the complete GGUF. Before launch, inspect the GGUF
header, the output scales and all 40 trained attention matrices. On reuse,
inspect the output scales. This does not inspect the GPU or replace a
full-file verification.
"""
import os
from hashlib import sha256


# File offset, byte count, SHA-256 and GGUF tensor name, in file order.
_RANGES = (
    (0, 11_127_616, 'aad573994d1bce37d79bed781ab96559c6836f3f0400310ee3314d8dfdfdcff7', 'header'),
    (357_719_360, 32_768, '1be26a65b54373475cadd00028fe6560dfa83428e7f5ca6c72068682e4bb3d11', 'output_hc_norm.weight'),
    (16_674_184_512, 2_097_152, 'd35a4f1144e6152ad6eaec3ac75125c822280dceeb7126691d71d52deef5d5c6', 'blk.11.attn_k.weight'),
    (16_676_281_664, 16_777_216, 'b12797d1aa51f668aa1ef2c4b3bce703bd6e3e2c5607b732ca3749d280785a82', 'blk.11.attn_output.weight'),
    (16_693_058_880, 33_554_432, '33d60624589e3bf6e93d79b8a872d85a17d46ea3f307a47870cbc3cbb82fff9f', 'blk.11.attn_q.weight'),
    (16_726_613_312, 2_097_152, '2a1af2720e66ce2461936f276198a33351ebaeae012bf46bb0a2f109686830f9', 'blk.11.attn_v.weight'),
    (16_728_710_464, 2_097_152, '4d003517e21ff2096cfb8b7d2cee45e16806e214cb28706eb632009609250c33', 'blk.15.attn_k.weight'),
    (16_730_807_616, 16_777_216, 'a36231131c67477ddd5658501baf183f709917716b9aa152f71fe53a1dd6e78e', 'blk.15.attn_output.weight'),
    (16_747_584_832, 33_554_432, '15c94a8ba0d67ee93a0e47ed40652398c0f7464a01a6cf88322ec983f575b3b1', 'blk.15.attn_q.weight'),
    (16_781_139_264, 2_097_152, '5798df81d71d5162895d17f5a726b5e5680ceb0fc1d9973d85986e923ba3e707', 'blk.15.attn_v.weight'),
    (16_783_236_416, 2_097_152, 'a346d1fabcd621e0312165cf445919144b0f9123438b1e8d448e492fb4d775a3', 'blk.19.attn_k.weight'),
    (16_785_333_568, 16_777_216, '90ad91390ad4490eeb1ba8976b720a5731c101fc655448275fed7e73e4b16eaf', 'blk.19.attn_output.weight'),
    (16_802_110_784, 33_554_432, '336dce65249a63f9166dcce25e851d36c3c7b1f9157eb8d6865996a0429d3a03', 'blk.19.attn_q.weight'),
    (16_835_665_216, 2_097_152, '806c11c162a90f7185b709e66110de73a19ed478420f62ae3dde6615910edac6', 'blk.19.attn_v.weight'),
    (16_837_762_368, 2_097_152, '392c3a6e16c0ab3bf171eb0a9bbf57b815da70b81c6206fd80efae2d4a5242ce', 'blk.23.attn_k.weight'),
    (16_839_859_520, 16_777_216, 'ec480ab39aca96ec0af48b8f10d27671d6472f851ff698b22dcd662e4496b00a', 'blk.23.attn_output.weight'),
    (16_856_636_736, 33_554_432, 'd098006ea030bd519ecfaf3af885ab4c50363bc7c6c27e4f8685eddbf8229b1c', 'blk.23.attn_q.weight'),
    (16_890_191_168, 2_097_152, '73b48285084da7005eab2764466df2f831c7dd480403226f7158f932e1e509bb', 'blk.23.attn_v.weight'),
    (16_892_288_320, 2_097_152, '20d1f6ecabf9d737c3225a9a2f039c5576077476484adc41abfe5f12561d8f5c', 'blk.27.attn_k.weight'),
    (16_894_385_472, 16_777_216, '24a75247c77b0a09c38239bd10d22f8d07e388ef5e118f1118fe183c88e41869', 'blk.27.attn_output.weight'),
    (16_911_162_688, 33_554_432, '007d80d1616dec012e4d4f043cd31d8049bd31bb9c383ac43b2344d8a32e8dd1', 'blk.27.attn_q.weight'),
    (16_944_717_120, 2_097_152, 'b895a1f498e74417629562c14d9e02540a9878494bf88a80111a20df6680e0f1', 'blk.27.attn_v.weight'),
    (16_946_814_272, 2_097_152, 'bc0c2cbcff11cd6a809748f78b0eb97bf6e89b324790f8ea1a384e34bdc61725', 'blk.3.attn_k.weight'),
    (16_948_911_424, 16_777_216, '339a803c278e09a8b3ca8329d1abd144314dac7a37765fa53f8d6d17b616fd35', 'blk.3.attn_output.weight'),
    (16_965_688_640, 33_554_432, '96d3c4ff6554839a97ac2659e121a9d75a47da563177b3d442759445a45984b5', 'blk.3.attn_q.weight'),
    (16_999_243_072, 2_097_152, '8ede9682e51132b3cb43a6f916006258ed4fdd9240095f92fa3f0e4aeef827e4', 'blk.3.attn_v.weight'),
    (17_001_340_224, 2_097_152, '239f643ba19062f6662bad93a8402ceeda23c9798d3ad4ccb3b109a437aecc40', 'blk.31.attn_k.weight'),
    (17_003_437_376, 16_777_216, '4be85375acd92c821411ef7eea4aaab2239977fe77a44db3d7bf15f5679f02cf', 'blk.31.attn_output.weight'),
    (17_020_214_592, 33_554_432, '8c7a12b1d638431774b58c1bab63576c276be98c5cc7bf8ad00f7c50dabbd77f', 'blk.31.attn_q.weight'),
    (17_053_769_024, 2_097_152, '9cfa7fdfa8652053ca2e0b374b82227f76f9c173309165364c33083c3c3d98e3', 'blk.31.attn_v.weight'),
    (17_055_866_176, 2_097_152, 'c7abd7066f29a1d76aafd92b8cb3d5cbdfc7af9f172f5c0c76cba20a849fc18f', 'blk.35.attn_k.weight'),
    (17_057_963_328, 16_777_216, 'c65a45889e97dcd060e1990b7fc2e5990e20a8f5333000a7d9566589dae8840f', 'blk.35.attn_output.weight'),
    (17_074_740_544, 33_554_432, '47506e086268bbb75c2b284ed144f88a1941c68f141c07850741fdb69ebc71df', 'blk.35.attn_q.weight'),
    (17_108_294_976, 2_097_152, 'f655856f5fbaccabe7d1f15d25af2a7847e82d5e58ff9a116e9f30652ba28317', 'blk.35.attn_v.weight'),
    (17_110_392_128, 2_097_152, 'aba35f0c3c8dbc3d1df939d5897d06d994a5a4bf853c94549537223ba58795dc', 'blk.39.attn_k.weight'),
    (17_112_489_280, 16_777_216, '2a93b3696465d94197d66f079b164ae20e46588d156b717e70c2e7eb9448b4a1', 'blk.39.attn_output.weight'),
    (17_129_266_496, 33_554_432, '7e1095ba0b51bd1c4a9b34cd20231af1e1f1614fe0d90283028fda3c8931ef72', 'blk.39.attn_q.weight'),
    (17_162_820_928, 2_097_152, '5d7efee051f0d57b1ca10655db7fc1fe87430b7e3340198a778e0976c6f4f9a4', 'blk.39.attn_v.weight'),
    (17_164_918_080, 2_097_152, 'b94e77851ee3644393f5b6d1eb4e372bfe8e125eecafdd00a44c6f626b2932e8', 'blk.7.attn_k.weight'),
    (17_167_015_232, 16_777_216, 'e8528e01a37b552897bbba053ca87a5f481f377a17e9fd75f21537f7736f81eb', 'blk.7.attn_output.weight'),
    (17_183_792_448, 33_554_432, 'a71429770558b7228eb0e995ef9398277a303a0d689f2675594ce6b8775f4a2c', 'blk.7.attn_q.weight'),
    (17_217_346_880, 2_097_152, '7ea2b96c04044097a0e2fe7e8e3d4a16d94c95895d8125148e6b923d3a74dcdf', 'blk.7.attn_v.weight'),
)


class Fit3Mismatch(ValueError):
    """A short read or a digest mismatch in a pinned range."""


def _verify_regions(stream, regions, check):
    # Reuse one block per reader. Never buffer a whole tensor or map the
    # file, which may be moved or truncated during a check.
    scratch = memoryview(bytearray(min(1024 * 1024, max(item[1] for item in regions))))
    for offset, remaining, expected, name in regions:
        stream.seek(offset)
        digest = sha256()
        while remaining:
            check()
            count = stream.readinto(scratch[:remaining])
            if not count:
                raise Fit3Mismatch('Incomplete Fit 3 file. Reinstall it under Models.')
            digest.update(scratch[:count])
            remaining -= count
        if digest.hexdigest() != expected:
            raise Fit3Mismatch(f'Fit 3 verification failed for {name}. Reinstall it under Models.')


def _parallel(weights, first, regions, split, check):
    from concurrent.futures import ThreadPoolExecutor, wait
    from threading import Event
    stop = Event()

    def poll():
        if stop.is_set():
            raise InterruptedError('Fit 3 check cancelled.')

    # Use independent file positions. Both handles must refer to the
    # same installed file. A path replacement cannot combine two files.
    with weights.open('rb') as second:
        if not os.path.samestat(os.fstat(first.fileno()), os.fstat(second.fileno())):
            raise Fit3Mismatch('Fit 3 changed during verification. Retry the check.')
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix='Fit3-check') as pool:
            other = pool.submit(_verify_regions, second, regions[split:], poll)
            try:
                _verify_regions(first, regions[:split], check)
                while not other.done():
                    check()
                    wait((other,), timeout=0.05)
                other.result()
            finally:
                stop.set()


def verify_fit3(weights, check, *, warm=False):
    regions = _RANGES[1:2] if warm else _RANGES
    check()
    split = 0
    if not warm:
        from local_inference_zm import zmath_call
        split = zmath_call('verification_split', [item[1] for item in regions], os.cpu_count() or 1)
    with weights.open('rb') as gguf:
        if split:
            _parallel(weights, gguf, regions, split, check)
        else:
            _verify_regions(gguf, regions, check)
    check()
