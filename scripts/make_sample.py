"""Build a self-contained H.264 + silent AAC fixture from the existing 16 s demo."""
from pathlib import Path

import av

folder = Path(__file__).resolve().parents[1] / 'src/dualsub/static/demo'
with av.open(str(folder / 'sync-check.mp4')) as source, av.open(str(folder / 'upload.mp4'), 'w') as dest:
    video = dest.add_stream_from_template(source.streams.video[0])
    audio = dest.add_stream('aac', rate=48000)
    samples = 0
    for packet in source.demux(video=0):
        if packet.dts is None:
            continue
        while samples < (packet.dts * packet.time_base + 1) * 48000 and samples < 16 * 48000:
            frame = av.AudioFrame(format='fltp', layout='stereo', samples=1024)
            frame.sample_rate = 48000
            frame.pts = samples
            for plane in frame.planes:
                plane.update(bytes(plane.buffer_size))
            dest.mux(audio.encode(frame))
            samples += frame.samples
        packet.stream = video
        dest.mux(packet)
    dest.mux(audio.encode())
