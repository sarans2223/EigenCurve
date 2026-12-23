const stateInfo = {
  stopped: {
    headline: "Not protected",
    advice: "Press Start",
    icon: '<svg viewBox="0 0 48 48"><path d="M24 8v16"></path><path d="M15 13a17 17 0 1 0 18 0"></path></svg>'
  },
  listening: {
    headline: "Listening",
    advice: "Wait a few seconds",
    icon: '<svg viewBox="0 0 48 48"><path d="M19 12v24"></path><path d="M29 12v24"></path></svg>'
  },
  green: {
    headline: "No warning signs",
    advice: "Still never share an OTP",
    icon: '<svg viewBox="0 0 48 48"><path d="m11 25 9 9 18-20"></path></svg>'
  },
  yellow: {
    headline: "Be careful",
    advice: "Verify who is calling",
    icon: '<svg viewBox="0 0 48 48"><path d="M24 8 43 40H5L24 8Z"></path><path d="M24 19v9"></path><path d="M24 34h.01"></path></svg>'
  },
  red: {
    headline: "Possible AI voice",
    advice: "Hang up and call a saved number",
    icon: '<svg viewBox="0 0 48 48"><path d="M24 8 43 40H5L24 8Z"></path><path d="M24 19v9"></path><path d="M24 34h.01"></path></svg>'
  },
  unavailable: {
    headline: "Can't check",
    advice: "Don't rely on this result",
    icon: '<svg viewBox="0 0 48 48"><path d="M12 24h24"></path></svg>'
  }
};

const demoResults = {
  stopped: { state: "stopped", reason: "Press Start to check a call." },
  listening: { state: "listening", reason: "Waiting for enough speech to check." },
  green: { state: "green", reason: "No warning signs were detected in this sample.", fake: 0.12, mismatch: 0.08, scam: 0 },
  yellow: { state: "yellow", reason: "One or more checks raised a concern. Verify who is calling.", fake: 0.42, mismatch: 0.31, scam: 0.64 },
  red: { state: "red", reason: "Several recent checks found a high AI-voice score.", fake: 0.91, mismatch: 0.72, scam: 0.55 },
  unavailable: { state: "unavailable", reason: "The checks could not run. Don't rely on this result." }
};

const elements = {
  banner: document.querySelector("#resultBanner"),
  headline: document.querySelector("#headline"),
  advice: document.querySelector("#advice"),
  bannerIcon: document.querySelector("#bannerIcon"),
  checkedTime: document.querySelector("#checkedTime"),
  reasonText: document.querySelector("#reasonText"),
  heardText: document.querySelector("#heardText"),
  simulatedLabel: document.querySelector("#simulatedLabel"),
  connection: document.querySelector("#connection"),
  connectionText: document.querySelector("#connectionText"),
  errorMessage: document.querySelector("#errorMessage"),
  callerName: document.querySelector("#callerName"),
  toggleCapture: document.querySelector("#toggleCapture"),
  demoControls: document.querySelector("#demoControls"),
  timeline: document.querySelector("#timeline"),
  emptyTimeline: document.querySelector("#emptyTimeline"),
  recordingFile: document.querySelector("#recordingFile"),
  fileName: document.querySelector("#fileName"),
  analyzeRecording: document.querySelector("#analyzeRecording"),
  uploadResult: document.querySelector("#uploadResult")
};

const metricElements = {
  fake: { value: document.querySelector("#fakeValue"), bar: document.querySelector("#fakeBar") },
  mismatch: { value: document.querySelector("#mismatchValue"), bar: document.querySelector("#mismatchBar") },
  scam: { value: document.querySelector("#scamValue"), bar: document.querySelector("#scamBar") }
};

const history = [];
const demoMode = new URLSearchParams(window.location.search).get("demo") === "1";
let captureModule;
let captureActive = false;
let captureStarting = false;
let uploadInProgress = false;
let sessionNumber = 0;

function setConnection(state, message) {
  elements.connection.dataset.state = state;
  elements.connectionText.textContent = message;
}

function showError(message) {
  elements.errorMessage.textContent = message;
  elements.errorMessage.hidden = false;
}

function clearError() {
  elements.errorMessage.textContent = "";
  elements.errorMessage.hidden = true;
}

function errorText(error) {
  if (error instanceof Error && error.message) return error.message;
  if (typeof error === "string" && error.trim()) return error;
  return "An unexpected error occurred.";
}

function normalizedScore(value) {
  return typeof value === "number" && Number.isFinite(value) && value >= 0 && value <= 1
    ? value * 100
    : null;
}

function normalizeResult(payload) {
  let data = payload;
  if (typeof data === "string") {
    try {
      data = JSON.parse(data);
    } catch {
      throw new Error("The server returned a result that could not be read.");
    }
  }

  if (!data || typeof data !== "object" || Array.isArray(data) || !stateInfo[data.state]) {
    throw new Error("The server returned an invalid result. Check the server version and try again.");
  }

  return {
    state: data.state,
    reason: typeof data.reason === "string" && data.reason.trim()
      ? data.reason.trim()
      : "No additional reason was provided.",
    text: typeof data.text === "string" ? data.text : "",
    simulated: data.simulated === true,
    scores: {
      fake: normalizedScore(data.fake),
      mismatch: normalizedScore(data.mismatch),
      scam: normalizedScore(data.scam)
    }
  };
}

function currentTime() {
  return new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit", second: "2-digit" });
}

function renderMetric(name, score, state) {
  const metric = metricElements[name];
  const track = metric.bar.parentElement;
  metric.bar.className = `score-fill state-${state}`;

  if (score === null) {
    metric.value.textContent = "Not available";
    metric.bar.style.width = "0%";
    track.setAttribute("aria-valuetext", "Not available");
    track.removeAttribute("aria-valuenow");
    return;
  }

  const roundedScore = Math.round(score);
  metric.value.textContent = `${roundedScore} / 100`;
  metric.bar.style.width = `${score}%`;
  track.setAttribute("aria-valuenow", String(roundedScore));
  track.setAttribute("aria-valuetext", `${roundedScore} out of 100`);
}

function renderHistory() {
  elements.timeline.replaceChildren();

  for (const entry of history) {
    const bar = document.createElement("span");
    bar.className = `timeline-bar state-${entry.state}`;
    bar.setAttribute("role", "listitem");
    bar.setAttribute("aria-label", entry.score === null
      ? `${stateInfo[entry.state].headline}; score not available`
      : `${stateInfo[entry.state].headline}; score ${Math.round(entry.score)} out of 100`);
    bar.title = entry.score === null
      ? `${stateInfo[entry.state].headline}: score not available`
      : `${stateInfo[entry.state].headline}: ${Math.round(entry.score)} / 100`;
    bar.style.height = `${entry.score === null ? 2 : entry.score * 0.72}px`;
    elements.timeline.append(bar);
  }

  elements.emptyTimeline.hidden = history.length > 0;
}

function renderResult(result, options = {}) {
  const info = stateInfo[result.state];
  elements.banner.className = `result-banner state-${result.state}`;
  elements.bannerIcon.innerHTML = info.icon;
  elements.headline.textContent = info.headline;
  elements.advice.textContent = info.advice;
  elements.reasonText.textContent = result.reason;
  elements.heardText.textContent = result.text || "No speech text detected.";
  if (options.updateTime !== false) {
    elements.checkedTime.textContent = currentTime();
    elements.checkedTime.dateTime = new Date().toISOString();
  }
  elements.simulatedLabel.hidden = !result.simulated;

  for (const name of Object.keys(metricElements)) {
    renderMetric(name, result.scores[name], result.state);
  }

  if (options.addToHistory !== false) {
    history.push({ state: result.state, score: result.scores.fake });
    if (history.length > 30) history.shift();
    renderHistory();
  }
}

function renderStopped() {
  renderResult({
    state: "stopped",
    reason: "Start checking to see why a result was given.",
    text: "",
    simulated: false,
    scores: { fake: null, mismatch: null, scam: null }
  }, { addToHistory: false, updateTime: false });
}

function syncControls() {
  elements.toggleCapture.textContent = captureStarting ? "Starting..." : captureActive ? "Stop" : "Start";
  elements.toggleCapture.disabled = captureStarting;
  elements.callerName.disabled = captureStarting || captureActive;
  for (const button of elements.demoControls.querySelectorAll("button")) {
    button.disabled = captureStarting || captureActive;
  }
}

async function loadCaptureModule() {
  const response = await fetch(new URL("./capture.js", import.meta.url), { method: "HEAD", cache: "no-store" });

  if (response.status === 404) {
    return {
      startCapture() {
        throw new Error("Live audio capture cannot start because web/capture.js is missing. Restore it and reload. You can still check a recording when the server is available.");
      },
      stopCapture() {}
    };
  }

  if (!response.ok) {
    throw new Error(`Could not check web/capture.js (HTTP ${response.status}). Check the web server and try again.`);
  }

  const module = await import("./capture.js");
  if (typeof module.startCapture !== "function" || typeof module.stopCapture !== "function") {
    throw new Error("web/capture.js must export startCapture and stopCapture. Restore the expected module and reload.");
  }
  return module;
}

function failLiveSession(message, stopCapture = false) {
  captureActive = false;
  captureStarting = false;
  sessionNumber += 1;
  syncControls();
  setConnection("error", "Live check unavailable");

  const finish = () => {
    showError(message);
    renderResult({
      state: "unavailable",
      reason: message,
      text: "",
      simulated: false,
      scores: { fake: null, mismatch: null, scam: null }
    });
  };

  if (!stopCapture || !captureModule) {
    finish();
    return;
  }

  Promise.resolve().then(() => captureModule.stopCapture()).then(finish, (error) => {
    finish(`${message} Stopping audio capture also failed: ${errorText(error)}. Close this tab to end capture, then reload before trying again.`);
  });
}

function receiveLiveResult(payload, session) {
  if (!captureActive || session !== sessionNumber) return;

  try {
    const result = normalizeResult(payload);
    clearError();
    setConnection("connected", "Connected");
    renderResult(result);
  } catch (error) {
    failLiveSession(`${errorText(error)} Stop and restart the check after confirming the server is responding.`, true);
  }
}

function receiveLiveError(error, session) {
  if (!captureActive || session !== sessionNumber) return;
  const cause = errorText(error).replace(/[.!?]+$/, "");
  const message = `Live checking stopped: ${cause}. Check audio permissions and the server connection, then press Start to try again.`;
  failLiveSession(message, true);
}

async function startLive() {
  captureStarting = true;
  captureActive = true;
  const session = ++sessionNumber;
  syncControls();
  clearError();
  setConnection("checking", "Starting live check");
  renderResult({
    state: "listening",
    reason: "Waiting for the first live check.",
    text: "",
    simulated: false,
    scores: { fake: null, mismatch: null, scam: null }
  }, { addToHistory: false, updateTime: false });

  try {
    captureModule = await loadCaptureModule();
    if (!captureActive || session !== sessionNumber) return;

    const name = elements.callerName.value || null;
    await captureModule.startCapture(
      (result) => receiveLiveResult(result, session),
      (error) => receiveLiveError(error, session),
      name
    );
    if (captureActive && session === sessionNumber) {
      captureStarting = false;
      syncControls();
      setConnection("connected", "Connected");
    }
  } catch (error) {
    if (session === sessionNumber) {
      const cause = errorText(error).replace(/[.!?]+$/, "");
      failLiveSession(`Live checking could not start: ${cause}. Check audio permissions and the server connection, then press Start to try again.`, true);
    }
  }
}

async function stopLive() {
  if (!captureActive) return;

  captureActive = false;
  captureStarting = false;
  sessionNumber += 1;
  syncControls();

  try {
    if (captureModule) await captureModule.stopCapture();
    clearError();
    setConnection("connected", "Connected");
    renderStopped();
  } catch (error) {
    const message = `Audio capture could not stop: ${errorText(error)}. Close this tab to end capture, then reload before trying again.`;
    setConnection("error", "Live check unavailable");
    showError(message);
    renderResult({
      state: "unavailable",
      reason: message,
      text: "",
      simulated: false,
      scores: { fake: null, mismatch: null, scam: null }
    });
  }
}

function responseFailureMessage(response, action) {
  return response.text().then((body) => {
    let detail = "";
    if ((response.headers.get("content-type") || "").includes("application/json") && body.trim()) {
      try {
        const parsed = JSON.parse(body);
        if (typeof parsed.detail === "string" && parsed.detail.trim()) detail = parsed.detail.trim();
      } catch {
        detail = "";
      }
    }
    return `${action} failed (HTTP ${response.status})${detail ? `: ${detail}` : ""}. Check that the VoiceShield server is running, then try again.`;
  });
}

async function loadSpeakers() {
  setConnection("checking", "Checking connection");

  try {
    const response = await fetch("/speakers");
    if (!response.ok) throw new Error(await responseFailureMessage(response, "Loading caller names"));

    const names = await response.json();
    if (!Array.isArray(names) || names.some((name) => typeof name !== "string")) {
      throw new Error("The server returned an invalid caller list. Check the server version and reload.");
    }

    const uniqueNames = [...new Set(names.map((name) => name.trim()).filter((name) => name && name !== "Unknown"))];
    for (const name of uniqueNames) {
      const option = document.createElement("option");
      option.value = name;
      option.textContent = name;
      elements.callerName.append(option);
    }

    setConnection("connected", "Connected");
  } catch (error) {
    const message = errorText(error).startsWith("Loading caller names failed")
      ? errorText(error)
      : `Can't reach the VoiceShield server: ${errorText(error)}. Start the server on localhost:8000, then reload this page.`;
    setConnection("error", "Server unavailable");
    showError(message);
    renderResult({
      state: "unavailable",
      reason: message,
      text: "",
      simulated: false,
      scores: { fake: null, mismatch: null, scam: null }
    });
  }
}

async function analyzeRecording() {
  const file = elements.recordingFile.files && elements.recordingFile.files[0];
  if (!file || uploadInProgress) return;

  uploadInProgress = true;
  elements.analyzeRecording.disabled = true;
  elements.uploadResult.textContent = `Checking ${file.name}...`;
  clearError();
  let serverResponded = false;

  const form = new FormData();
  form.append("file", file);
  if (elements.callerName.value) form.append("name", elements.callerName.value);

  try {
    const response = await fetch("/analyze", { method: "POST", body: form });
    serverResponded = true;
    if (!response.ok) throw new Error(await responseFailureMessage(response, "Recording check"));

    const payload = await response.json();
    const result = normalizeResult(payload);
    renderResult(result);
    elements.uploadResult.textContent = `${stateInfo[result.state].headline}: ${result.reason}`;
    setConnection("connected", "Connected");
  } catch (error) {
    const cause = errorText(error);
    const message = cause.startsWith("Recording check failed (HTTP ")
      ? cause
      : `Recording check failed: ${cause.replace(/[.!?]+$/, "")}. Choose another audio file or check the server, then try again.`;
    elements.uploadResult.textContent = message;
    if (!serverResponded) setConnection("error", "Server unavailable");
    showError(message);
    renderResult({
      state: "unavailable",
      reason: message,
      text: "",
      simulated: false,
      scores: { fake: null, mismatch: null, scam: null }
    });
  } finally {
    uploadInProgress = false;
    elements.analyzeRecording.disabled = !elements.recordingFile.files.length;
  }
}

function runDemo(state) {
  const sample = demoResults[state];
  if (!sample) return;

  clearError();
  const result = normalizeResult({
    ...sample,
    text: state === "green" ? "I will call you when I get home." : "",
    simulated: true
  });
  renderResult(result);
}

elements.toggleCapture.addEventListener("click", () => {
  if (captureActive) {
    void stopLive();
  } else {
    void startLive();
  }
});

elements.recordingFile.addEventListener("change", () => {
  const file = elements.recordingFile.files && elements.recordingFile.files[0];
  elements.fileName.textContent = file ? file.name : "No file selected";
  elements.analyzeRecording.disabled = !file || uploadInProgress;
  elements.uploadResult.textContent = "";
});

elements.analyzeRecording.addEventListener("click", () => {
  void analyzeRecording();
});

if (demoMode) {
  elements.demoControls.hidden = false;
  for (const button of elements.demoControls.querySelectorAll("[data-demo-state]")) {
    button.addEventListener("click", () => runDemo(button.dataset.demoState));
  }
}

syncControls();
renderStopped();
void loadSpeakers();
