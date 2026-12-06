// Scan a label from the field home page with the browser's barcode detector.
//
// The button only appears where the browser has BarcodeDetector and a camera (Chrome on
// Android). A read code fills the search field and submits it: the server, or the service
// worker without a connection, resolves it like a typed label, serial number or QR URL.
(function () {
  "use strict";

  var WANTED = ["qr_code", "data_matrix", "code_128", "code_39"];
  var INTERVAL = 200;

  var button = document.getElementById("scan");
  var panel = document.getElementById("scanner");
  var video = document.getElementById("scanner-video");
  var close = document.getElementById("scanner-close");
  var failure = document.getElementById("scan-error");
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

  function start() {
    failure.hidden = true;
    BarcodeDetector.getSupportedFormats()
      .then(function (supported) {
        var formats = WANTED.filter(function (format) { return supported.indexOf(format) >= 0; });
        if (!formats.length) throw new Error("no supported barcode format");
        detector = new BarcodeDetector({ formats: formats });
        return navigator.mediaDevices.getUserMedia({
          video: { facingMode: { ideal: "environment" } },
          audio: false,
        });
      })
      .then(function (opened) {
        stream = opened;
        video.srcObject = opened;
        button.hidden = true;
        panel.hidden = false;
        panel.scrollIntoView({ block: "nearest" });
        return video.play();
      })
      .then(schedule)
      .catch(function () {
        stop();
        failure.hidden = false;
      });
  }

  button.addEventListener("click", start);
  if (close) close.addEventListener("click", stop);
  document.addEventListener("visibilitychange", function () {
    if (document.hidden) stop();
  });
  window.addEventListener("pagehide", stop);
})();
