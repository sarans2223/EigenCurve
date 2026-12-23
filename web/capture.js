let activeSession = null;

function cleanup(session) {
  if (!session || session.stopping) return;
  session.stopping = true;

  if (activeSession === session) activeSession = null;
  if (session.worklet) session.worklet.port.close();
  if (session.socket && session.socket.readyState < WebSocket.CLOSING) {
    session.socket.close();
  }
  if (session.source) session.source.disconnect();
  if (session.silentOutput) session.silentOutput.disconnect();
  if (session.context && session.context.state !== "closed") {
    void session.context.close();
  }
  if (session.stream) {
    for (const track of session.stream.getTracks()) track.stop();
  }
}

function fail(session, message) {
  cleanup(session);
  if (!session.errorReported) {
    session.errorReported = true;
    session.onError(new Error(message));
  }
}

export function startCapture(onResult, onError, name) {
  stopCapture();

  let displayPromise;
  try {
    displayPromise = navigator.mediaDevices.getDisplayMedia({
      video: true,
      audio: {
        echoCancellation: false,
        noiseSuppression: false,
        autoGainControl: false,
      },
    });
  } catch (error) {
    onError(new Error(`Could not start screen sharing: ${error.message || error}`));
    return;
  }

  const session = {
    onResult,
    onError,
    errorReported: false,
    stopping: false,
    stream: null,
    context: null,
    source: null,
    silentOutput: null,
    worklet: null,
    socket: null,
  };
  activeSession = session;

  void (async () => {
    try {
      const stream = await displayPromise;
      if (session.stopping || activeSession !== session) {
        for (const track of stream.getTracks()) track.stop();
        return;
      }
      session.stream = stream;

      const audioTracks = stream.getAudioTracks();
      if (audioTracks.length === 0) {
        fail(session, "No audio track was shared. Select a tab or screen with audio.");
        return;
      }

      for (const track of stream.getTracks()) {
        track.addEventListener("ended", () => {
          if (!session.stopping) fail(session, "Screen sharing ended.");
        }, { once: true });
      }

      const context = new AudioContext({ sampleRate: 16000 });
      session.context = context;
      await context.audioWorklet.addModule(new URL("./collector.js", import.meta.url));
      if (session.stopping || activeSession !== session) return;

      const socket = new WebSocket("ws://localhost:8000/ws");
      session.socket = socket;
      socket.addEventListener("open", () => {
        if (session.stopping || activeSession !== session) return;
        if (name) socket.send(JSON.stringify({ name }));
        session.source = context.createMediaStreamSource(stream);
        session.worklet = new AudioWorkletNode(context, "pcm-collector", {
          numberOfInputs: 1,
          numberOfOutputs: 1,
          outputChannelCount: [1],
        });
        session.silentOutput = context.createGain();
        session.silentOutput.gain.value = 0;
        session.worklet.port.onmessage = (event) => {
          if (session.stopping || socket.readyState !== WebSocket.OPEN) return;
          socket.send(event.data);
        };
        session.source.connect(session.worklet);
        session.worklet.connect(session.silentOutput);
        session.silentOutput.connect(context.destination);
      });
      socket.addEventListener("message", (event) => {
        if (session.stopping) return;
        try {
          onResult(JSON.parse(event.data));
        } catch (error) {
          fail(session, `Invalid response from the analysis server: ${error.message}`);
        }
      });
      socket.addEventListener("error", () => {
        fail(session, "Could not connect to the analysis server at localhost:8000.");
      });
      socket.addEventListener("close", () => {
        if (!session.stopping) fail(session, "The analysis server connection closed.");
      });
    } catch (error) {
      if (session.stopping || activeSession !== session) return;
      const message = error && error.name === "NotAllowedError"
        ? "Screen sharing was cancelled or permission was denied."
        : `Audio capture failed: ${error.message || error}`;
      fail(session, message);
    }
  })();
}

export function stopCapture() {
  if (activeSession) cleanup(activeSession);
}
