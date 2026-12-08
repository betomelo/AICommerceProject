// Merchant dashboard: drag-and-drop onto the upload box, and show the chosen file's name.
// The form works without this script (the box is a <label> for the file input).
(function () {
  var input = document.getElementById("file");
  var zone = document.getElementById("dropzone");
  if (!input || !zone) return;
  var title = document.getElementById("drop-title");
  var sub = document.getElementById("drop-sub");

  function show() {
    var f = input.files && input.files[0];
    if (!f) return;
    title.textContent = f.name;
    sub.textContent = Math.max(1, Math.round(f.size / 1024)) + " KB. Choose Check file to see what passes.";
  }
  input.addEventListener("change", show);
  ["dragenter", "dragover"].forEach(function (t) {
    zone.addEventListener(t, function (e) { e.preventDefault(); zone.classList.add("over"); });
  });
  ["dragleave", "drop"].forEach(function (t) {
    zone.addEventListener(t, function (e) { e.preventDefault(); zone.classList.remove("over"); });
  });
  zone.addEventListener("drop", function (e) {
    if (!e.dataTransfer || !e.dataTransfer.files.length) return;
    input.files = e.dataTransfer.files;
    show();
  });
})();
