const protection = document.getElementById("protection");
const statusCard = document.getElementById("status-card");
const statusText = document.getElementById("status");
const reasonText = document.getElementById("reason");
const captureErrorText = document.getElementById("capture-error");
const simulatedLabel = document.getElementById("simulated");
const startButton = document.getElementById("start");
const stopButton = document.getElementById("stop");
let currentState = null;
let startAttempt = 0;

function sendMessage(message) {
  return new Promise((resolve, reject) => {
    chrome.runtime.sendMessage(message, (response) => {
      if (chrome.runtime.lastError) {
        reject(new Error(chrome.runtime.lastError.message));
        return;
      }
      resolve(response);
    });
  });
}

function scoreText(value) {
  return typeof value === "number" && Number.isFinite(value)
    ? `${Math.round(value * 100)}%`
    : "Not available";
}

function renderReport(report) {
  const reportElement = document.getElementById("report");
  reportElement.hidden = !report;
  if (!report) return;

  document.getElementById("report-ended").hidden = report.endedEarly !== true;
  document.getElementById("report-duration").textContent =
    `${Number(report.durationSeconds || 0).toFixed(1)} s`;
  document.getElementById("report-count").textContent = String(report.resultsCount || 0);
  document.getElementById("report-colors").textContent =
    `${report.greenCount || 0} / ${report.yellowCount || 0} / ${report.redCount || 0}`;
  document.getElementById("report-fake").textContent = scoreText(report.highestFake);
  document.getElementById("report-mismatch").textContent = scoreText(report.highestMismatch);
  document.getElementById("report-scam").textContent = scoreText(report.highestScam);
  document.getElementById("report-verdict").textContent = report.verdict || "Not enough data";

  const reasons = document.getElementById("report-reasons");
  reasons.replaceChildren();
  const warningReasons = Array.isArray(report.warningReasons) ? report.warningReasons : [];
  for (const reason of warningReasons.length ? warningReasons : ["None recorded."]) {
    const item = document.createElement("li");
    item.textContent = reason;
    reasons.appendChild(item);
  }
  document.getElementById("report-simulated").hidden = report.simulated !== true;
}

function render(state) {
  if (!state) return;
  currentState = state;
  const protectedNow = state.protected === true && state.status === "connected";
  protection.textContent = protectedNow ? "Monitoring" : "Not protected";
  protection.className = protectedNow ? "protected" : "not-protected";

  const resultState = state.state;
  const cardClass = protectedNow && ["green", "yellow", "red"].includes(resultState)
    ? resultState
    : state.status === "error" ? "error" : "unavailable";
  statusCard.className = `status-card ${cardClass}`;
  statusText.textContent = resultState || (state.status === "starting"
    ? "Connecting"
    : state.status === "stopping" ? "Stopping"
      : state.status === "error" ? "Error" : "Stopped");
  reasonText.textContent = state.reason || "No analysis result yet.";
  captureErrorText.textContent = state.captureError || "";
  captureErrorText.hidden = !state.captureError;
  document.getElementById("fake").textContent = scoreText(state.fake);
  document.getElementById("mismatch").textContent = scoreText(state.mismatch);
  document.getElementById("scam").textContent = scoreText(state.scam);
  simulatedLabel.hidden = state.simulated !== true;

  const running = ["starting", "connected", "stopping"].includes(state.status);
  startButton.disabled = running;
  stopButton.disabled = !["starting", "connected"].includes(state.status);
  renderReport(state.report);
}

function showStartError(reason, detail = "") {
  const failedState = {
    ...(currentState || {}),
    status: "error",
    protected: false,
    state: null,
    reason,
    captureError: detail,
    report: null,
  };
  render(failedState);
  void sendMessage({ type: "PANEL_START_FAILED", reason, captureError: detail }).catch(() => {});
}

chrome.runtime.onMessage.addListener((message) => {
  if (message.type === "PANEL_STATE") render(message.payload);
});

startButton.addEventListener("click", () => {
  if (["starting", "connected", "stopping"].includes(currentState?.status)) return;

  const thisAttempt = ++startAttempt;
  const tabId = currentState?.rememberedTabId;
  render({
    ...(currentState || {}),
    status: "starting",
    protected: false,
    state: null,
    reason: "Preparing capture...",
    report: null,
  });
  let captureResult = null;
  if (Number.isInteger(tabId)) {
    captureResult = new Promise((resolve) => {
      try {
        chrome.tabCapture.getMediaStreamId({ targetTabId: tabId }, (streamId) => {
          resolve({
            streamId,
            error: chrome.runtime.lastError?.message || null,
          });
        });
      } catch (error) {
        resolve({ streamId: null, error: error.message || String(error) });
      }
    });
  }

  if (!captureResult) {
    if (thisAttempt === startAttempt) {
      const detail = currentState?.toolbarClickReceived
        ? "No remembered tab was provided to the side panel."
        : "The toolbar click did not reach chrome.action.onClicked.";
      showStartError("Open the WhatsApp tab, click the VoiceShield icon, then press Start.", detail);
    }
    return;
  }

  void captureResult.then(({ streamId, error: captureError }) => {
    if (thisAttempt !== startAttempt) return;
    if (captureError || !streamId) {
      showStartError(
        "Open the WhatsApp tab, click the VoiceShield icon, then press Start.",
        captureError || "Chrome did not return a tab capture stream ID.",
      );
      return;
    }
    void sendMessage({ type: "PANEL_START", tabId, streamId }).then((response) => {
      if (thisAttempt === startAttempt && response && response.error) {
        showStartError(response.error, response.detail || "");
      }
    }).catch((error) => {
      if (thisAttempt === startAttempt) showStartError(error.message);
    });
  });
});

stopButton.addEventListener("click", () => {
  if (!currentState || !["starting", "connected"].includes(currentState.status)) return;
  startAttempt += 1;
  render({ ...currentState, status: "stopping", protected: false, reason: "Stopping capture..." });
  void sendMessage({ type: "PANEL_STOP" }).then((response) => {
    if (response && response.error) {
      render({ ...currentState, status: "error", protected: false, reason: response.error });
    }
  }).catch((error) => {
    render({ ...currentState, status: "error", protected: false, reason: error.message });
  });
});

sendMessage({ type: "GET_STATE" }).then((state) => {
  if (startAttempt === 0) render(state);
}).catch((error) => {
  if (startAttempt === 0) {
    render({ status: "error", protected: false, reason: error.message });
  }
});
