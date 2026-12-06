// Scan a label from the field home page with the browser's barcode detector.
//
// The button only appears where the browser has BarcodeDetector and a camera (Chrome on
// Android). A read code fills the search field and submits it: the server, or the service
// worker without a connection, resolves it like a typed label, serial number or QR URL.
//
// Small codes (a Data Matrix engraved on a carabiner) need a high resolution, zoom so the
// phone can stay at a distance where it focuses, and light: zoom and light controls appear
// when the camera offers them.
(function () {
  "use strict";

  var WANTED = ["qr_code", "data_matrix", "code_128", "code_39"];
  var INTERVAL = 200;
  var CAMERA_KEY = "gwiriek-scan-camera";

  var button = document.getElementById("scan");
  var panel = document.getElementById("scanner");
  var video = document.getElementById("scanner-video");
  var close = document.getElementById("scanner-close");
  var failure = document.getElementById("scan-error");
  var zoom = document.getElementById("scanner-zoom");
  var zoomInput = document.getElementById("scanner-zoom-input");
  var torch = document.getElementById("scanner-torch");
  var search = document.querySelector("form.search");
  if (!button || !panel || !video || !search) return;
  if (!("BarcodeDetector" in window) || !window.isSecureContext) return;
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) return;

  var detector = null;
  var stream = null;
  var timer = null;

  button.hidden = false;

  function stop() {
    if (timer) clearTimeout(timer);
    timer = null;
    if (stream) stream.getTracks().forEach(function (track) { track.stop(); });
    stream = null;
    video.srcObject = null;
    zoom.hidden = true;
    torch.hidden = true;
    torch.setAttribute("aria-pressed", "false");
    panel.hidden = true;
    button.hidden = false;
  }

  function schedule() {
    if (stream) timer = setTimeout(tick, INTERVAL);
  }

  function tick() {
    if (!stream) return;
    if (video.readyState < 2) return schedule();
    detector.detect(video).then(function (codes) {
      var code = codes.find(function (found) { return found.rawValue && found.rawValue.trim(); });
      if (code && stream) found(code.rawValue.trim());
      else schedule();
    }, schedule);
  }

  function found(value) {
    stop();
    if (navigator.vibrate) navigator.vibrate(80);
    search.elements.q.value = value;
    search.submit();
  }

  function setUpControls(track) {
    // Continuous focus, then zoom and light when the camera has them; all optional.
    var capabilities = track && track.getCapabilities ? track.getCapabilities() : {};
    if ((capabilities.focusMode || []).indexOf("continuous") >= 0) {
      track.applyConstraints({ advanced: [{ focusMode: "continuous" }] }).catch(function () {});
    }
    if (capabilities.zoom && capabilities.zoom.max > capabilities.zoom.min) {
      zoomInput.min = capabilities.zoom.min;
      zoomInput.max = capabilities.zoom.max;
      zoomInput.step = capabilities.zoom.step || 0.1;
      zoomInput.value = track.getSettings().zoom || capabilities.zoom.min;
      zoomInput.oninput = function () {
        track.applyConstraints({ advanced: [{ zoom: Number(zoomInput.value) }] }).catch(function () {});
      };
      zoom.hidden = false;
    }
    if (capabilities.torch) {
      torch.onclick = function () {
        var on = torch.getAttribute("aria-pressed") !== "true";
        track.applyConstraints({ advanced: [{ torch: on }] }).then(function () {
          torch.setAttribute("aria-pressed", String(on));
        }, function () {});
      };
      torch.hidden = false;
    }
  }

  function remembered() {
    try {
      return window.localStorage.getItem(CAMERA_KEY);
    } catch (error) {
      return null;
    }
  }

  function remember(deviceId) {
    try {
      window.localStorage.setItem(CAMERA_KEY, deviceId);
    } catch (error) {
      // Private browsing: the camera is chosen again next time.
    }
  }

  function open(constraints) {
    var video = Object.assign({ width: { ideal: 1920 }, height: { ideal: 1080 } }, constraints);
    return navigator.mediaDevices.getUserMedia({ video: video, audio: false });
  }

  function stopStream(opened) {
    opened.getTracks().forEach(function (track) { track.stop(); });
  }

  async function capabilities(track) {
    // Chrome fills in the camera's capabilities shortly after the stream starts.
    for (var waited = 0; waited < 1500; waited += 100) {
      var known = track.getCapabilities ? track.getCapabilities() : {};
      if (known.focusMode) return known;
      await new Promise(function (resolve) { setTimeout(resolve, 100); });
    }
    return track.getCapabilities ? track.getCapabilities() : {};
  }

  async function autofocuses(opened) {
    var track = opened.getVideoTracks()[0];
    var known = await capabilities(track);
    return (known.focusMode || []).indexOf("continuous") >= 0;
  }

  async function openCamera() {
    // The browser's default rear camera can be a fixed-focus wide angle, unable to read a
    // small code up close: prefer a rear camera with continuous autofocus, remembered on
    // this phone. Phones rarely open two cameras at once, so each is closed before the next.
    var saved = remembered();
    if (saved) {
      try {
        return await open({ deviceId: { exact: saved } });
      } catch (error) {
        // The camera is gone: choose again.
      }
    }
    var opened = await open({ facingMode: { ideal: "environment" } });
    if (await autofocuses(opened)) {
      remember(opened.getVideoTracks()[0].getSettings().deviceId);
      return opened;
    }
    var first = opened.getVideoTracks()[0].getSettings().deviceId;
    stopStream(opened);
    var devices = (await navigator.mediaDevices.enumerateDevices()).filter(function (device) {
      return device.kind === "videoinput" && device.deviceId !== first;
    });
    for (var i = 0; i < devices.length; i++) {
      var other;
      try {
        other = await open({ deviceId: { exact: devices[i].deviceId } });
      } catch (error) {
        continue;
      }
      var facing = other.getVideoTracks()[0].getSettings().facingMode;
      if (facing !== "user" && (await autofocuses(other))) {
        remember(devices[i].deviceId);
        return other;
      }
      stopStream(other);
    }
    return open({ deviceId: { exact: first } });
  }

  async function start() {
    failure.hidden = true;
    try {
      var supported = await BarcodeDetector.getSupportedFormats();
      var formats = WANTED.filter(function (format) { return supported.indexOf(format) >= 0; });
      if (!formats.length) throw new Error("no supported barcode format");
      detector = new BarcodeDetector({ formats: formats });
      stream = await openCamera();
      video.srcObject = stream;
      button.hidden = true;
      panel.hidden = false;
      panel.scrollIntoView({ block: "nearest" });
      await video.play();
      schedule();
      var track = stream.getVideoTracks()[0];
      await capabilities(track);
      if (stream) setUpControls(track);
    } catch (error) {
      stop();
      failure.hidden = false;
    }
  }

  button.addEventListener("click", start);
  if (close) close.addEventListener("click", stop);
  document.addEventListener("visibilitychange", function () {
    if (document.hidden) stop();
  });
  window.addEventListener("pagehide", stop);
})();
