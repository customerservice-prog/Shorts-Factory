(function (root) {
  "use strict";

  const RANGE_SIZE = 16 * 1024 * 1024;
  const RANGE_THRESHOLD = 128 * 1024 * 1024;

  function checkCanceled(signal) {
    if (signal && signal.aborted) {
      const error = new Error("Save canceled.");
      error.name = "AbortError";
      throw error;
    }
  }

  async function writeResponse(response, output, expectedBytes, signal, progress) {
    if (!response.body || typeof response.body.getReader !== "function") {
      throw new Error("Your browser could not stream this file. Use the browser download option.");
    }
    const reader = response.body.getReader();
    let written = 0;
    let finished = false;
    try {
      while (true) {
        checkCanceled(signal);
        const part = await reader.read();
        if (part.done) {
          finished = true;
          break;
        }
        if (!part.value || !part.value.byteLength) continue;
        if (written + part.value.byteLength > expectedBytes) {
          throw new Error("The export changed during download. Please try again.");
        }
        await output.write(part.value);
        written += part.value.byteLength;
        progress(written);
      }
      if (written !== expectedBytes) {
        throw new Error("The download stopped before the entire file was saved. Please try again.");
      }
      return written;
    } finally {
      if (!finished) await reader.cancel().catch(function () {});
      reader.releaseLock();
    }
  }

  async function saveToHandle(options) {
    const { handle, receipt, request, signal, onProgress, onSaved, confirm } = options;
    const bytes = Number(receipt.bytes);
    if (!Number.isSafeInteger(bytes) || bytes <= 0) {
      throw new Error("This export is empty or no longer available.");
    }
    checkCanceled(signal);
    const output = await handle.createWritable();
    let closed = false;
    try {
      const report = typeof onProgress === "function" ? onProgress : function () {};
      const useRanges = bytes > RANGE_THRESHOLD && /\.mp4$/i.test(receipt.filename || "");
      const partSize = useRanges ? RANGE_SIZE : bytes;
      for (let start = 0; start < bytes; start += partSize) {
        checkCanceled(signal);
        const end = Math.min(start + partSize, bytes);
        const headers = useRanges ? { Range: "bytes=" + start + "-" + (end - 1) } : {};
        const response = await request(receipt.download_url, { headers, signal });
        if (useRanges) {
          const expected = "bytes " + start + "-" + (end - 1) + "/" + bytes;
          if (response.status !== 206 || response.headers.get("content-range") !== expected) {
            if (response.body) await response.body.cancel().catch(function () {});
            throw new Error("The export changed during download. Please try again.");
          }
        } else if (response.status !== 200) {
          if (response.body) await response.body.cancel().catch(function () {});
          throw new Error("The server could not send the complete export. Please try again.");
        }
        await writeResponse(response, output, end - start, signal,
          function (written) { report(start + written, bytes); });
      }
      checkCanceled(signal);
      await output.close();
      closed = true;
    } catch (error) {
      if (!closed) await output.abort().catch(function () {});
      throw error;
    }

    // Reaching the end of an HTTP response alone never authorizes deletion.
    // The browser's file writer must close successfully first.
    if (typeof onSaved === "function") await onSaved();
    try {
      return { saved: true, confirmed: true, result: await confirm() };
    } catch (error) {
      return { saved: true, confirmed: false, cleanupError: error };
    }
  }

  const api = { saveToHandle };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (root) root.StudioDownloads = api;
})(typeof window !== "undefined" ? window : null);
