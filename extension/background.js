let currentState = {
  status: "stopped",
  protected: false,
  state: null,
  fake: null,
  mismatch: null,
  scam: null,
  reason: "Not monitoring audio.",
  simulated: false,
  captureError: null,
  toolbarClickReceived: false,
  activeTabGranted: false,
  report: null,
  rememberedTabId: null,
  activeTabId: null,
};
let rememberedTabId = null;
let rememberedTabWrite = Promise.resolve();
let toolbarClickReceived = false;
let activeTabGranted = false;
let activeTabId = null;
let currentOperationId = null;
let pendingStartRequestId = null;
let offscreenCreation = null;

function publishState(nextState) {
  if (Object.prototype.hasOwnProperty.call(nextState, "activeTabId")) {
    activeTabId = nextState.activeTabId;
  }
  currentState = {
    ...nextState,
    rememberedTabId,
    toolbarClickReceived,
    activeTabGranted,
    activeTabId,
  };
  void chrome.runtime.sendMessage({ type: "PANEL_STATE", payload: currentState }).catch(() => {});
}

function setNotProtected(status, reason, extra = {}) {
  publishState({
    ...currentState,
    status,
    protected: false,
    state: null,
    fake: null,
    mismatch: null,
    scam: null,
    reason,
    simulated: false,
    captureError: extra.captureError || null,
    ...extra,
  });
}

async function ensureOffscreenDocument() {
  if (await chrome.offscreen.hasDocument()) return;
  if (!offscreenCreation) {
    offscreenCreation = chrome.offscreen.createDocument({
      url: "offscreen.html",
      reasons: ["USER_MEDIA"],
      justification: "Capture tab audio for live voice analysis.",
    }).finally(() => {
      offscreenCreation = null;
    });
  }
  await offscreenCreation;
}

function sendOffscreen(message) {
  return chrome.runtime.sendMessage({ ...message, target: "offscreen" });
}

function checkActiveTabAccess(tabId) {
  return new Promise((resolve) => {
    chrome.tabs.get(tabId, (tab) => {
      const error = chrome.runtime.lastError?.message || null;
      const granted = !error && Boolean(tab && (tab.url || tab.pendingUrl));
      resolve({
        granted,
        error: error || (granted
          ? null
          : "Chrome did not expose the remembered tab URL; temporary activeTab access may be missing."),
      });
    });
  });
}

async function refreshStateFromOffscreen(quiet = false) {
  await rememberedTabWrite;
  const storedTab = await chrome.storage.session.get("rememberedTabId");
  if (Number.isInteger(storedTab.rememberedTabId)) {
    rememberedTabId = storedTab.rememberedTabId;
    toolbarClickReceived = true;
    const access = await checkActiveTabAccess(rememberedTabId);
    activeTabGranted = access.granted;
  }
  if (!await chrome.offscreen.hasDocument()) return currentState;

  const state = await sendOffscreen({ type: "GET_SESSION_STATE" });
  if (!state || typeof state.status !== "string") {
    throw new Error("The offscreen document returned an invalid session state.");
  }
  if (currentOperationId === null) currentOperationId = state.operationId;
  if (state.operationId === currentOperationId) {
    const restoredState = { ...state, rememberedTabId };
    if (quiet) {
      activeTabId = restoredState.activeTabId;
      currentState = {
        ...restoredState,
        toolbarClickReceived,
        activeTabGranted,
        activeTabId,
      };
    } else {
      publishState(restoredState);
    }
  }
  return currentState;
}

void refreshStateFromOffscreen().catch((error) => {
  if (currentOperationId === null) {
    setNotProtected("error", `Could not restore capture state: ${error.message || error}`);
  }
});

void chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: false }).catch((error) => {
  console.error("Could not disable automatic side-panel action handling:", error);
});

chrome.action.onClicked.addListener((tab) => {
  const openingPanel = chrome.sidePanel.open({ windowId: tab.windowId });
  if (typeof tab.id === "number") {
    rememberedTabId = tab.id;
    toolbarClickReceived = true;
    activeTabGranted = false;
    publishState({
      ...currentState,
      rememberedTabId,
      toolbarClickReceived: true,
      activeTabGranted: false,
      captureError: null,
    });
    void checkActiveTabAccess(tab.id).then((access) => {
      if (rememberedTabId !== tab.id) return;
      activeTabGranted = access.granted;
      publishState({
        ...currentState,
        toolbarClickReceived: true,
        activeTabGranted,
      });
    });
    rememberedTabWrite = chrome.storage.session.set({ rememberedTabId }).catch((error) => {
      console.error("Could not remember the selected tab:", error);
    });
  }
  void openingPanel.catch((error) => {
    console.error("Could not open the VoiceShield side panel:", error);
  });
});

chrome.tabs.onRemoved.addListener((tabId) => {
  void refreshStateFromOffscreen().then(() => {
    if (tabId !== activeTabId) return;
    const thisOperation = crypto.randomUUID();
    currentOperationId = thisOperation;
    activeTabId = null;
    setNotProtected("stopping", "Captured tab closed. Preparing report...", {
      activeTabId: null,
    });
    void sendOffscreen({
      type: "STOP_CAPTURE",
      operationId: thisOperation,
      endedEarly: true,
      reason: "Captured tab closed.",
      activeTabId: null,
    }).catch((error) => {
      setNotProtected("error", `Could not finish the report: ${error.message || error}`);
    });
  }).catch((error) => {
    console.error("Could not check the active capture after tab close:", error);
  });
});

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message.target === "offscreen") return false;

  if (message.type === "GET_STATE") {
    void refreshStateFromOffscreen()
      .then(() => sendResponse(currentState))
      .catch((error) => {
        const errorState = {
          status: "error",
          protected: false,
          state: null,
          fake: null,
          mismatch: null,
          scam: null,
          reason: `Could not restore capture state: ${error.message || error}`,
          simulated: false,
          report: currentState.report,
          rememberedTabId,
          activeTabGranted,
          activeTabId,
        };
        if (currentOperationId === null) publishState(errorState);
        sendResponse(errorState);
      });
    return true;
  }

  if (message.type === "SESSION_STATE") {
    if (message.payload) {
      if (currentOperationId === null) currentOperationId = message.payload.operationId;
      if (message.payload.operationId === currentOperationId) {
        publishState({ ...message.payload, rememberedTabId });
      }
    }
    sendResponse({ ok: true });
    return false;
  }

  if (message.type === "PANEL_START_FAILED") {
    pendingStartRequestId = null;
    void (async () => {
      await refreshStateFromOffscreen(true);
      if (["starting", "connected", "stopping"].includes(currentState.status)) {
        sendResponse({ error: "A capture is already running or stopping." });
        return;
      }
      const thisOperation = crypto.randomUUID();
      currentOperationId = thisOperation;
      activeTabId = null;
      setNotProtected("error", message.reason || "Could not start tab capture.", {
        activeTabId: null,
        report: null,
        captureError: message.captureError || null,
      });
      if (await chrome.offscreen.hasDocument()) {
        await sendOffscreen({
          type: "STOP_CAPTURE",
          operationId: thisOperation,
          clearReport: true,
          activeTabId: null,
          status: "error",
          reason: message.reason || "Could not start tab capture.",
          captureError: message.captureError || null,
        });
      }
      sendResponse({ ok: true });
    })().catch((error) => {
      sendResponse({ error: error.message || String(error) });
    });
    return true;
  }

  if (message.type === "PANEL_START") {
    const requestId = crypto.randomUUID();
    pendingStartRequestId = requestId;
    void (async () => {
      await refreshStateFromOffscreen(true);
      if (requestId !== pendingStartRequestId) {
        sendResponse({ error: "Capture start was cancelled." });
        return;
      }
      if (message.tabId !== rememberedTabId) {
        pendingStartRequestId = null;
        sendResponse({
          error: "Open the WhatsApp tab, click the VoiceShield icon, then press Start.",
        });
        return;
      }
      const access = await checkActiveTabAccess(message.tabId);
      activeTabGranted = access.granted;
      if (!access.granted) {
        pendingStartRequestId = null;
        publishState({ ...currentState, activeTabGranted: false });
        sendResponse({
          error: "Open the WhatsApp tab, click the VoiceShield icon, then press Start.",
          detail: access.error,
        });
        return;
      }
      if (["starting", "connected", "stopping"].includes(currentState.status)) {
        pendingStartRequestId = null;
        publishState(currentState);
        sendResponse({ error: "Capture is already running or stopping." });
        return;
      }

      const thisOperation = crypto.randomUUID();
      pendingStartRequestId = null;
      currentOperationId = thisOperation;
      activeTabId = message.tabId;
      setNotProtected("starting", "Starting tab audio capture...", {
        activeTabId,
        report: null,
        captureError: null,
      });

      try {
        await ensureOffscreenDocument();
        if (thisOperation !== currentOperationId) {
          sendResponse({ error: "Capture start was cancelled." });
          return;
        }
        await sendOffscreen({
          type: "STOP_CAPTURE",
          operationId: thisOperation,
          clearReport: true,
          activeTabId,
          status: "starting",
          reason: "Starting tab audio capture...",
        });
        if (thisOperation !== currentOperationId) {
          sendResponse({ error: "Capture start was cancelled." });
          return;
        }
        const response = await sendOffscreen({
          type: "START_CAPTURE",
          operationId: thisOperation,
          streamId: message.streamId,
          activeTabId,
        });
        if (thisOperation !== currentOperationId) {
          sendResponse({ error: "Capture start was cancelled." });
          return;
        }
        if (response && response.error) throw new Error(response.error);
        sendResponse({ ok: true });
      } catch (error) {
        if (thisOperation !== currentOperationId) {
          sendResponse({ error: "Capture start was cancelled." });
          return;
        }
        activeTabId = null;
        setNotProtected("error", `Could not start capture: ${error.message || error}`, {
          activeTabId: null,
        });
        sendResponse({ error: error.message || String(error) });
      }
    })().catch((error) => {
      if (requestId !== pendingStartRequestId) {
        sendResponse({ error: "Capture start was cancelled." });
        return;
      }
      pendingStartRequestId = null;
      setNotProtected("error", `Could not start capture: ${error.message || error}`);
      sendResponse({ error: error.message || String(error) });
    });
    return true;
  }

  if (message.type === "PANEL_STOP") {
    pendingStartRequestId = null;
    const thisOperation = crypto.randomUUID();
    currentOperationId = thisOperation;
    activeTabId = null;
    setNotProtected("stopping", "Stopping capture...", { activeTabId: null });
    void sendOffscreen({
      type: "STOP_CAPTURE",
      operationId: thisOperation,
      endedEarly: false,
      reason: "Monitoring stopped.",
      activeTabId: null,
    }).then((response) => {
      if (response && response.error) throw new Error(response.error);
      sendResponse({ ok: true });
    }).catch((error) => {
      setNotProtected("error", `Could not stop capture: ${error.message || error}`);
      sendResponse({ ok: false, error: error.message || String(error) });
    });
    return true;
  }

  return false;
});
