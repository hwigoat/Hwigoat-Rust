"""Same generated silent 1440p fixture for both engines. No external media."""
from pathlib import Path
import hashlib,sys,subprocess
import imageio_ffmpeg
import prepare_media_probe as p
def generate(directory):
    # Explicitly replace only the two direct assets after verification of the original fixture.
    for name,args in [("hwigoat-direct.mp4",["-c:v","libx264","-preset","veryfast","-movflags","+faststart"]),("hwigoat-direct.webm",["-c:v","libvpx-vp9","-deadline","realtime","-cpu-used","6","-row-mt","1"])]:
        target=directory/name
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),"-v","error","-nostdin","-f","lavfi","-i","testsrc2=size=2560x1440:rate=30:duration=24","-an","-pix_fmt","yuv420p","-b:v","6500k","-g","60",*args,"-y",str(target)],check=True,timeout=300)
        raw=target.read_bytes()
        assert 100000<len(raw)<32_000_000
        print(f"ENGINE_AB_FIXTURE {name} sha={hashlib.sha256(raw).hexdigest()} bytes={len(raw)}")
root=Path(sys.argv[1]).resolve(strict=True)
p.prepare(root)
d=root/"components/servo/examples"
generate(d)
(d/"hwigoat-media-probe.html").write_bytes(Path(__file__).with_name("engine_ab.html").read_bytes())
