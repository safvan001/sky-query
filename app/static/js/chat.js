(function () {
  "use strict";

  // Unique ID for this browser tab's conversation.  Persists within the tab
  // session; each new page load (or cleared storage) starts a fresh chat.
  const SESSION_ID = (
    typeof crypto !== "undefined" && crypto.randomUUID
      ? crypto.randomUUID()
      : Math.random().toString(36).slice(2) + Date.now().toString(36)
  );

  const chatEl = document.getElementById("chat");
  const inputEl = document.getElementById("input-text");
  const btnSend = document.getElementById("btn-send");
  const btnMic = document.getElementById("btn-mic");
  const micLabel = document.getElementById("mic-label");
  const ttsPlayer = document.getElementById("tts-player");

  let recording = false;
  let audioContext = null;
  let mediaStream = null;
  let sourceNode = null;
  let processorNode = null;
  let silentGain = null;
  const sampleChunks = [];

  function writeString(view, offset, str) {
    for (let i = 0; i < str.length; i++) {
      view.setUint8(offset + i, str.charCodeAt(i));
    }
  }

  function encodeWavMono(samples, sampleRate) {
    const bytesPerSample = 2;
    const dataSize = samples.length * bytesPerSample;
    const buffer = new ArrayBuffer(44 + dataSize);
    const view = new DataView(buffer);
    writeString(view, 0, "RIFF");
    view.setUint32(4, 36 + dataSize, true);
    writeString(view, 8, "WAVE");
    writeString(view, 12, "fmt ");
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, sampleRate, true);
    view.setUint32(28, sampleRate * bytesPerSample, true);
    view.setUint16(32, bytesPerSample, true);
    view.setUint16(34, 16, true);
    writeString(view, 36, "data");
    view.setUint32(40, dataSize, true);
    let offset = 44;
    for (let i = 0; i < samples.length; i++, offset += 2) {
      const s = Math.max(-1, Math.min(1, samples[i]));
      view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true);
    }
    return buffer;
  }

  function mergeFloatChunks(chunks) {
    let total = 0;
    for (const c of chunks) total += c.length;
    const out = new Float32Array(total);
    let pos = 0;
    for (const c of chunks) {
      out.set(c, pos);
      pos += c.length;
    }
    return out;
  }

  function appendMessage(role, text, options) {
    const div = document.createElement("div");
    div.className = "msg msg-" + role;
    if (options && options.error) div.classList.add("msg-error");
    const p = document.createElement("p");
    p.style.margin = "0";
    p.textContent = text;
    div.appendChild(p);
    if (options && options.meta) {
      const meta = document.createElement("div");
      meta.className = "msg-meta";
      meta.textContent = options.meta;
      div.appendChild(meta);
    }
    chatEl.appendChild(div);
    chatEl.scrollTop = chatEl.scrollHeight;
    return div;
  }

  function appendLoading() {
    const div = document.createElement("div");
    div.className = "msg msg-assistant";
    div.setAttribute("aria-busy", "true");
    const p = document.createElement("p");
    p.style.margin = "0";
    p.textContent = "Thinking…";
    div.appendChild(p);
    chatEl.appendChild(div);
    chatEl.scrollTop = chatEl.scrollHeight;
    return div;
  }

  function playTts(mime, base64) {
    if (!base64 || !mime) return;
    ttsPlayer.pause();
    ttsPlayer.src = "data:" + mime + ";base64," + base64;
    ttsPlayer.play().catch(function () {});
  }

  function flightMeta(flight) {
    if (!flight || typeof flight !== "object") return "";
    const parts = [];
    if (flight.flight_number) parts.push(flight.flight_number);
    if (flight.terminal != null && flight.terminal !== "") parts.push("T" + flight.terminal);
    if (flight.status) parts.push(String(flight.status));
    return parts.join(" · ");
  }

  async function handleResponse(res) {
    const data = await res.json().catch(function () {
      return { ok: false, error: "Invalid response from server." };
    });
    if (!res.ok || data.ok === false) {
      const err = data.error || data.message || "Request failed.";
      appendMessage("assistant", err, { error: true });
      return;
    }
    const meta = flightMeta(data.flight);
    appendMessage("assistant", data.message || "", meta ? { meta } : undefined);
    if (data.audio_base64 && data.audio_mime) {
      playTts(data.audio_mime, data.audio_base64);
    }
  }

  async function sendText() {
    const text = inputEl.value.trim();
    if (!text) return;
    inputEl.value = "";
    appendMessage("user", text);
    btnSend.disabled = true;
    const loading = appendLoading();
    try {
      const res = await fetch("/query?tts=true", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ text: text, tts: true, session_id: SESSION_ID }),
      });
      loading.remove();
      await handleResponse(res);
    } catch (e) {
      loading.remove();
      appendMessage("assistant", "Network error. Check your connection.", { error: true });
    } finally {
      btnSend.disabled = false;
    }
  }

  async function sendAudioWav(wavBuffer) {
    appendMessage("user", "[Voice query]");
    const loading = appendLoading();
    const blob = new Blob([wavBuffer], { type: "audio/wav" });
    const fd = new FormData();
    fd.append("audio", blob, "query.wav");
    fd.append("tts", "true");
    fd.append("session_id", SESSION_ID);
    try {
      const res = await fetch("/query", {
        method: "POST",
        body: fd,
        headers: { Accept: "application/json" },
      });
      loading.remove();
      await handleResponse(res);
    } catch (e) {
      loading.remove();
      appendMessage("assistant", "Network error. Check your connection.", { error: true });
    }
  }

  function stopRecordingNodes() {
    if (processorNode) {
      try {
        processorNode.disconnect();
      } catch (e) {}
      processorNode = null;
    }
    if (sourceNode) {
      try {
        sourceNode.disconnect();
      } catch (e) {}
      sourceNode = null;
    }
    if (silentGain) {
      try {
        silentGain.disconnect();
      } catch (e) {}
      silentGain = null;
    }
    if (mediaStream) {
      mediaStream.getTracks().forEach(function (t) {
        t.stop();
      });
      mediaStream = null;
    }
    if (audioContext) {
      audioContext.close().catch(function () {});
      audioContext = null;
    }
  }

  async function startRecording() {
    if (recording) return;
    sampleChunks.length = 0;
    mediaStream = await navigator.mediaDevices.getUserMedia({ audio: true });
    audioContext = new AudioContext();
    await audioContext.resume();
    sourceNode = audioContext.createMediaStreamSource(mediaStream);
    processorNode = audioContext.createScriptProcessor(4096, 1, 1);
    processorNode.onaudioprocess = function (e) {
      const ch0 = e.inputBuffer.getChannelData(0);
      sampleChunks.push(new Float32Array(ch0));
    };
    silentGain = audioContext.createGain();
    silentGain.gain.value = 0;
    sourceNode.connect(processorNode);
    processorNode.connect(silentGain);
    silentGain.connect(audioContext.destination);
    recording = true;
    btnMic.setAttribute("aria-pressed", "true");
    micLabel.textContent = "Stop";
  }

  async function stopRecordingAndSend() {
    if (!recording) return;
    recording = false;
    btnMic.setAttribute("aria-pressed", "false");
    micLabel.textContent = "Mic";
    const ctx = audioContext;
    const rate = ctx ? ctx.sampleRate : 44100;
    const merged = mergeFloatChunks(sampleChunks);
    stopRecordingNodes();
    if (merged.length < rate * 0.3) {
      appendMessage(
        "system",
        "Recording too short. Hold Mic to speak, then tap Stop when finished."
      );
      return;
    }
    const wav = encodeWavMono(merged, rate);
    await sendAudioWav(wav);
  }

  btnSend.addEventListener("click", function () {
    sendText();
  });

  inputEl.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendText();
    }
  });

  btnMic.addEventListener("click", function () {
    if (!recording) {
      startRecording().catch(function (err) {
        appendMessage(
          "assistant",
          "Microphone error: " + (err && err.message ? err.message : String(err)),
          { error: true }
        );
      });
    } else {
      stopRecordingAndSend();
    }
  });

  appendMessage(
    "assistant",
    "Hi. Ask for a flight by number, for example: “What gate is BA256?” Use the mic to ask by voice."
  );
})();
