import sounddevice as sd
import numpy as np
def cb(indata, frames, time, status):
    print("Shape:", indata.shape)
    raise sd.CallbackStop()

with sd.InputStream(samplerate=22050, blocksize=1024, channels=1, dtype="float32", callback=cb):
    sd.sleep(1000)
