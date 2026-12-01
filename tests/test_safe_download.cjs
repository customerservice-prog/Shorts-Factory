const assert = require("node:assert/strict");
const {saveToHandle} = require("../static/safe-download.js");

function response(parts, status = 200, range = null) {
  let index = 0;
  return {
    status,
    headers: new Map(range ? [["content-range", range]] : []),
    body: {
      async cancel() {},
      getReader() {
        return {
          async read() { return index < parts.length ? {done: false, value: parts[index++]} : {done: true}; },
          async cancel() {},
          releaseLock() {}
        };
      }
    }
  };
}

function fixture(overrides = {}) {
  const events = [];
  const output = {
    async write(part) { events.push("write:" + part.byteLength); },
    async close() { events.push("close"); },
    async abort() { events.push("abort"); }
  };
  const options = {
    handle: {async createWritable() { events.push("create"); return output; }},
    receipt: {bytes: 4, filename: "clip_01.mp4", download_url: "/download?receipt=example"},
    signal: new AbortController().signal,
    async request() { events.push("request"); return response([new Uint8Array(2), new Uint8Array(2)]); },
    onSaved() { events.push("saved"); },
    async confirm() { events.push("confirm"); return {status: "saved"}; },
    ...overrides
  };
  return {events, output, options};
}

(async () => {
  {
    const f = fixture();
    const result = await saveToHandle(f.options);
    assert.equal(result.confirmed, true);
    assert.deepEqual(f.events, ["create", "request", "write:2", "write:2", "close", "saved", "confirm"]);
  }
  {
    const f = fixture({async request() { return response([new Uint8Array(3)]); }});
    await assert.rejects(() => saveToHandle(f.options), /entire file/);
    assert.equal(f.events.includes("abort"), true);
    assert.equal(f.events.includes("confirm"), false, "a truncated transfer must never delete media");
  }
  {
    const f = fixture({async request() { return response([new Uint8Array(5)]); }});
    await assert.rejects(() => saveToHandle(f.options), /export changed/);
    assert.equal(f.events.includes("confirm"), false);
  }
  {
    const f = fixture();
    f.output.close = async () => { throw new Error("Disk is full"); };
    await assert.rejects(() => saveToHandle(f.options), /Disk is full/);
    assert.equal(f.events.includes("confirm"), false, "a failed disk close must retain the server copy");
    assert.equal(f.events.includes("abort"), true);
  }
  {
    const controller = new AbortController();
    const f = fixture({signal: controller.signal});
    f.output.write = async () => { controller.abort(); };
    await assert.rejects(() => saveToHandle(f.options), error => error.name === "AbortError");
    assert.equal(f.events.includes("confirm"), false, "cancellation must retain the server copy");
    assert.equal(f.events.includes("abort"), true);
  }
  {
    const f = fixture({async confirm() { throw new Error("Cleanup temporarily unavailable"); }});
    const result = await saveToHandle(f.options);
    assert.equal(result.saved, true);
    assert.equal(result.confirmed, false);
    assert.match(result.cleanupError.message, /temporarily unavailable/);
    assert.equal(f.events.includes("close"), true);
    assert.equal(f.events.includes("abort"), false, "cleanup failure must not undo a successfully saved file");
  }
  {
    const size = 128 * 1024 * 1024 + 5;
    const ranges = [];
    const f = fixture({
      receipt: {bytes: size, filename: "long_video.mp4", download_url: "/download?receipt=same-token"},
      async request(url, options) {
        assert.equal(url, "/download?receipt=same-token");
        const match = /^bytes=(\d+)-(\d+)$/.exec(options.headers.Range);
        assert.ok(match, "large videos must retain bounded sequential Range requests");
        const start = Number(match[1]), end = Number(match[2]);
        ranges.push([start, end]);
        // Virtual chunks avoid allocating a large test video; the writer sees
        // the same byte lengths and asynchronous chunk flow as a real stream.
        return response([{byteLength: end - start + 1}], 206, `bytes ${start}-${end}/${size}`);
      }
    });
    let received = 0;
    f.output.write = async part => { received += part.byteLength; };
    const result = await saveToHandle(f.options);
    assert.equal(result.confirmed, true);
    assert.equal(ranges.length, 9);
    assert.deepEqual(ranges[0], [0, 16 * 1024 * 1024 - 1]);
    assert.deepEqual(ranges[8], [128 * 1024 * 1024, size - 1]);
    assert.equal(received, size);
    assert.ok(f.events.indexOf("close") < f.events.indexOf("confirm"));
  }
  {
    const f = fixture({
      receipt: {bytes: 129 * 1024 * 1024, filename: "long_video.mp4", download_url: "/download"},
      async request() { return response([{byteLength: 1}], 206, "bytes 0-0/1"); }
    });
    await assert.rejects(() => saveToHandle(f.options), /export changed/);
    assert.equal(f.events.includes("confirm"), false);
  }
  console.log("Safe download checks passed: confirmation follows disk close; failures and cancellation retain server files; large files use bounded ranges.");
})().catch(error => { console.error(error); process.exitCode = 1; });
