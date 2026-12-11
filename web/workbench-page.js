// Compose independent objective-practice and writing controllers at the workbench boundary.
(function (root) {
  "use strict";

  function create(dependencies) {
    const writing = root.VerbaWorkbenchWriting.create(dependencies, root.VerbaWorkbenchReading.elapsedLabel);
    const reading = root.VerbaWorkbenchReading.create(dependencies, writing);
    return { ...reading, clearClock: writing.clearClock };
  }

  root.VerbaWorkbenchPage = { create };
})(window);
