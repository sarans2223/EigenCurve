class PcmCollector extends AudioWorkletProcessor {
  constructor() {
    super();
    this.block = new Float32Array(16000);
    this.offset = 0;
  }

  process(inputs, outputs) {
    const channels = inputs[0] || [];
    const outputChannels = outputs[0] || [];
    for (const output of outputChannels) output.fill(0);

    if (channels.length === 0) return true;
    const frameCount = channels[0].length;

    for (let frame = 0; frame < frameCount; frame += 1) {
      let sample = 0;
      for (const channel of channels) sample += channel[frame] || 0;
      sample /= channels.length;
      this.block[this.offset] = Math.max(-1, Math.min(1, sample));
      this.offset += 1;

      if (this.offset === this.block.length) {
        const pcm = new ArrayBuffer(32000);
        const view = new DataView(pcm);
        for (let index = 0; index < this.block.length; index += 1) {
          const sampleValue = this.block[index];
          view.setInt16(index * 2, sampleValue < 0
            ? sampleValue * 32768
            : sampleValue * 32767, true);
        }
        this.port.postMessage(pcm, [pcm]);
        this.offset = 0;
      }
    }

    return true;
  }
}

registerProcessor("pcm-collector", PcmCollector);
