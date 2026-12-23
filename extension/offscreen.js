let activeSession = null;
let generation = 0;
let startupPromise = Promise.resolve();
let lastState = {
  operationId: null,
  status: "stopped",
  protected: false,
  state: null,
  fake: null,
  mismatch: null,
  scam: null,
  reason: "Not monitoring audio.",
  simulated: false,
  captureError: null,
  report: null,
  activeTabId: null,
};

function broadcastState(state) {
  lastState = state;
  chrome.runtime.sendMessage({ type: "SESSION_STATE", payload: lastState }).catch(() => {});
}

function notify(session, status, extra = {}) {
  broadcastState({
    operationId: session.operationId,
    activeTabId: session.activeTabId,
    status,
    protected: false,
    state: null,
    fake: null,
    mismatch: null,
    scam: null,
    reason: extra.reason || "Not protected.",
    simulated: false,
    captureError: null,
    report: null,
    ...extra,
  });
}

function stopSession(session) {
  if (!session || session.stopping) return;
  session.stopping = true;
  if (activeSession === session) activeSession = null;

  if (session.worklet) session.worklet.port.close();
  if (session.socket && session.socket.readyState < WebSocket.CLOSING) {
    session.socket.close();
  }
  if (session.playbackSource) session.playbackSource.disconnect();
  if (session.sendSource) session.sendSource.disconnect();
  if (session.worklet) session.worklet.disconnect();
  if (session.playbackContext && session.playbackContext.state !== "closed") {
    void session.playbackContext.close();
  }
  if (session.sendContext && session.sendContext.state !== "closed") {
    void session.sendContext.close();
  }
  if (session.stream) {
    for (const track of session.stream.getTracks()) track.stop();
  }
}

function createReport(session, endedEarly) {
  const hasRed = session.redCount > 0;
  const hasYellow = session.yellowCount > 0;
  let verdict = "Not enough data";
  if (hasRed) verdict = "Warning";
  else if (hasYellow) verdict = "Caution";
  else if (session.greenCount > 0 && !session.hadError) verdict = "No warning detected";

  return {
    durationSeconds: Math.round((Date.now() - session.startedAt) / 100) / 10,
    resultsCount: session.resultsCount,
    greenCount: session.greenCount,
    yellowCount: session.yellowCount,
    redCount: session.redCount,
    highestFake: session.highestFake,
    highestMismatch: session.highestMismatch,
    highestScam: session.highestScam,
    warningReasons: session.warningReasons,
    verdict,
    simulated: session.simulated,
    endedEarly,
  };
}

function emptyReport(endedEarly) {
  return {
    durationSeconds: 0,
    resultsCount: 0,
    greenCount: 0,
    yellowCount: 0,
    redCount: 0,
    highestFake: null,
    highestMismatch: null,
    highestScam: null,
    warningReasons: [],
    verdict: "Not enough data",
    simulated: false,
    endedEarly,
  };
}

function finishSession(
  session,
  endedEarly,
  reason,
  operationId = session.operationId,
  activeTabId = session.activeTabId,
) {
  if (!session || session.ended) return lastState.report;
  session.ended = true;
  stopSession(session);
  const report = createReport(session, endedEarly);
  notify({ ...session, operationId, activeTabId }, endedEarly ? "error" : "stopped", {
    protected: false,
    state: null,
    fake: null,
    mismatch: null,
    scam: null,
    reason,
    simulated: session.simulated,
    report,
  });
  return report;
}

function failSession(session, reason) {
  if (!session || session.ended || activeSession !== session) return;
  session.hadError = true;
  finishSession(session, true, reason);
}

function availableScore(value) {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function recordResult(session, result) {
  session.resultsCount += 1;
  if (result.state === "green") session.greenCount += 1;
  if (result.state === "yellow") session.yellowCount += 1;
  if (result.state === "red") session.redCount += 1;
  if (result.state === "unavailable") session.hadError = true;
  if (result.simulated === true) session.simulated = true;

  const fake = availableScore(result.fake);
  const mismatch = availableScore(result.mismatch);
  const scam = availableScore(result.scam);
  if (fake !== null) session.highestFake = Math.max(session.highestFake ?? fake, fake);
  if (mismatch !== null) session.highestMismatch = Math.max(session.highestMismatch ?? mismatch, mismatch);
  if (scam !== null) session.highestScam = Math.max(session.highestScam ?? scam, scam);
  if (["yellow", "red"].includes(result.state) && result.reason
      && !session.warningReasons.includes(result.reason)) {
    session.warningReasons.push(result.reason);
  }
}

async function startSession(operationId, streamId, activeTabId) {
  const thisGeneration = ++generation;
  stopSession(activeSession);
  const session = {
    operationId,
    activeTabId,
    generation: thisGeneration,
    stopping: false,
    ended: false,
    hadError: false,
    stream: null,
    socket: null,
    playbackContext: null,
    sendContext: null,
    playbackSource: null,
    sendSource: null,
    worklet: null,
    startedAt: Date.now(),
    resultsCount: 0,
    greenCount: 0,
    yellowCount: 0,
    redCount: 0,
    highestFake: null,
    highestMismatch: null,
    highestScam: null,
    warningReasons: [],
    simulated: false,
  };
  activeSession = session;
  notify(session, "starting", { reason: "Starting tab audio capture..." });

  try {
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        mandatory: {
          chromeMediaSource: "tab",
          chromeMediaSourceId: streamId,
        },
      },
      video: false,
    });
    if (thisGeneration !== generation || activeSession !== session) {
      for (const track of stream.getTracks()) track.stop();
      return;
    }
    session.stream = stream;
    if (stream.getAudioTracks().length === 0) {
      throw new Error("The selected tab has no audio track.");
    }

    for (const track of stream.getTracks()) {
      track.addEventListener("ended", () => {
        if (!session.stopping) failSession(session, "Tab audio ended.");
      }, { once: true });
    }

    session.playbackContext = new AudioContext();
    session.playbackSource = session.playbackContext.createMediaStreamSource(stream);
    session.playbackSource.connect(session.playbackContext.destination);
    await session.playbackContext.resume();

    session.sendContext = new AudioContext({ sampleRate: 16000 });
    await session.sendContext.audioWorklet.addModule("collector.js");
    if (thisGeneration !== generation || activeSession !== session) return;

    session.socket = new WebSocket("ws://localhost:8000/ws");
    session.socket.addEventListener("open", () => {
      if (session.stopping || activeSession !== session) return;
      session.sendSource = session.sendContext.createMediaStreamSource(stream);
      session.worklet = new AudioWorkletNode(session.sendContext, "pcm-collector", {
        numberOfInputs: 1,
        numberOfOutputs: 1,
        outputChannelCount: [1],
      });
      session.worklet.port.onmessage = (event) => {
        if (!session.stopping && session.socket.readyState === WebSocket.OPEN) {
          session.socket.send(event.data);
        }
      };
      session.sendSource.connect(session.worklet);
      session.worklet.connect(session.sendContext.destination);
      notify(session, "connected", {
        protected: true,
        state: "listening",
        reason: "Listening for speech...",
      });
    });
    session.socket.addEventListener("message", (event) => {
      if (session.stopping || session.ended || activeSession !== session) return;
      try {
        const result = JSON.parse(event.data);
        if (!result || typeof result !== "object") {
          throw new Error("The server returned an invalid analysis result.");
        }
        recordResult(session, result);
        const unavailable = result.state === "unavailable";
        notify(session, "connected", {
          protected: !unavailable,
          state: result.state || "unavailable",
          fake: availableScore(result.fake),
          mismatch: availableScore(result.mismatch),
          scam: availableScore(result.scam),
          reason: result.reason || "",
          simulated: result.simulated === true,
        });
      } catch (error) {
        session.hadError = true;
        failSession(session, `Invalid analysis server response: ${error.message}`);
      }
    });
    session.socket.addEventListener("error", () => {
      failSession(session, "Could not connect to the analysis server.");
    });
    session.socket.addEventListener("close", () => {
      if (!session.stopping) failSession(session, "Analysis server disconnected.");
    });
  } catch (error) {
    if (thisGeneration === generation && activeSession === session) {
      session.hadError = true;
      failSession(session, `Audio capture failed: ${error.message || error}`);
    }
  }
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message.target !== "offscreen") return false;

  if (message.type === "GET_SESSION_STATE") {
    sendResponse(lastState);
    return false;
  }

  if (message.type === "STOP_CAPTURE") {
    generation += 1;
    const session = activeSession;
    stopSession(session);
    void startupPromise.then(() => {
      if (message.clearReport) {
        if (session) session.ended = true;
        lastState = {
          ...lastState,
          operationId: message.operationId,
          activeTabId: message.activeTabId ?? null,
          status: message.status || "stopped",
          protected: false,
          state: null,
          reason: message.reason || lastState.reason,
          captureError: message.captureError || null,
          report: null,
        };
      } else if (session && !session.ended) {
        finishSession(
          session,
          message.endedEarly === true,
          message.reason || "Monitoring stopped.",
          message.operationId,
          message.activeTabId ?? null,
        );
      } else {
        broadcastState({
          ...lastState,
          operationId: message.operationId,
          activeTabId: message.activeTabId ?? null,
          status: "stopped",
          protected: false,
          state: null,
          reason: message.reason || "Monitoring stopped.",
          report: lastState.report || emptyReport(message.endedEarly === true),
        });
      }
      sendResponse({ ok: true, report: lastState.report });
    }).catch((error) => {
      sendResponse({ error: error.message || String(error) });
    });
    return true;
  }

  if (message.type === "START_CAPTURE") {
    startupPromise = startSession(message.operationId, message.streamId, message.activeTabId);
    void startupPromise.then(() => {
      sendResponse({ ok: true });
    }).catch((error) => {
      sendResponse({ error: error.message || String(error) });
    });
    return true;
  }

  return false;
});
