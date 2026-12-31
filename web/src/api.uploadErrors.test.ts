/**
 * What the seven file-upload methods do with a failed answer.
 *
 * Each of them posts a FormData body, so none can go through `request()` (it
 * sets `Content-Type: application/json`, which would break the multipart
 * boundary). They used to build their own error from `body.detail ||
 * JSON.stringify(body)`, which meant three things the other methods did not
 * have to put up with:
 *
 *  - a coded failure (`{code, title, hint, ref}`, no `detail` key) reached the
 *    user as raw JSON, so a professor who uploaded a bad SDF read
 *    `{"code":"E2020","title":...}` instead of the sentence and the ref;
 *  - a 422 `detail` array reached the user as raw JSON;
 *  - a 401 never cleared the key the server had just rejected, and never told
 *    the app, because only `failAuthenticated` does either.
 *
 * The guards at the top are the half that must NOT change: a plain-string
 * `detail` is passed through byte for byte. `FirstRunPage.isStationMissingError`
 * matches `/station not found/i` against the message, so its recovery path
 * depends on exactly that.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { api, ApiError, AUTH_LOST_EVENT, hasStoredApiKey, setApiKey } from "./api";

type Row = [name: string, call: () => Promise<unknown>, path: string];

const file = () => new File(["x"], "library.sdf");

/** The seven methods, with the path each one posts to. */
const CALLS: Row[] = [
  ["uploadReceptor", () => api.uploadReceptor("S", "T", file(), "structure"), "/stations/S/receptors/T/upload"],
  ["uploadStructures", () => api.uploadStructures("S", file()), "/stations/S/ligands/upload/structures"],
  ["importLigandCsv", () => api.importLigandCsv("S", file()), "/stations/S/ligands/csv/import"],
  ["runBenchmark", () => api.runBenchmark("S", { mode: "demo" }), "/stations/S/results/benchmark"],
  ["computeVsMetrics", () => api.computeVsMetrics("S", file()), "/stations/S/results/vs-metrics"],
  ["importStationZip", () => api.importStationZip(file()), "/stations/import-zip"],
  ["parseBatchCsv", () => api.parseBatchCsv("S", file()), "/stations/S/batch/csv/parse"],
];

/** A method that already goes through `failAuthenticated`: what the seven must match. */
const SHARED_PATH_CONTROL: Row = ["listStations (shared path)", () => api.listStations(), "/stations"];

const E2020 = {
  code: "E2020",
  title: "The ligand could not be read",
  hint: "The SMILES or structure file could not be parsed. Check the SMILES in a drawing tool, or supply an SDF.",
  ref: "7KQ-4F2",
};
const E2020_TEXT =
  "The ligand could not be read. The SMILES or structure file could not be parsed. " +
  "Check the SMILES in a drawing tool, or supply an SDF. (E2020 \u00b7 ref 7KQ-4F2)";

/**
 * Answer every fetch with a fresh Response (a body can be read once, so a shared
 * one would make a second call in a test fail for the wrong reason).
 */
function stubFetch(reply: { status: number; body?: unknown; raw?: string; statusText?: string }) {
  const fn = vi.fn(
    async (_url: unknown, _init?: RequestInit) =>
      new Response(reply.raw ?? JSON.stringify(reply.body), {
        status: reply.status,
        statusText: reply.statusText ?? "",
        headers: { "content-type": "application/json" },
      }),
  );
  vi.stubGlobal("fetch", fn);
  return fn;
}

async function failure(call: () => Promise<unknown>): Promise<unknown> {
  try {
    await call();
  } catch (e) {
    return e;
  }
  throw new Error("expected the call to reject");
}

function messageOf(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
  sessionStorage.clear();
});

describe("a plain-string detail is passed through unchanged (guards)", () => {
  it.each(CALLS)("%s: {detail} comes back as the message", async (_name, call) => {
    stubFetch({ status: 400, body: { detail: "Empty upload" } });
    expect(messageOf(await failure(call))).toBe("Empty upload");
  });

  it.each(CALLS)("%s: 'Station not found' still matches FirstRunPage's recovery test", async (_name, call) => {
    stubFetch({ status: 404, body: { detail: "Station not found" } });
    const message = messageOf(await failure(call));
    expect(message).toBe("Station not found");
    expect(/station not found/i.test(message)).toBe(true);
  });

  it.each(CALLS)("%s: a non-JSON answer reads as the HTTP status text", async (_name, call) => {
    stubFetch({ status: 502, raw: "<html>bad gateway</html>", statusText: "Bad Gateway" });
    expect(messageOf(await failure(call))).toBe("Bad Gateway");
  });
});

describe("a coded failure is readable and keeps its fields", () => {
  it.each(CALLS)("%s: E2020 becomes an ApiError whose message is the sentence", async (_name, call) => {
    stubFetch({ status: 400, body: E2020 });
    const e = await failure(call);
    expect(messageOf(e).startsWith("{")).toBe(false);
    expect(messageOf(e)).toBe(E2020_TEXT);
    expect(e).toBeInstanceOf(ApiError);
    expect((e as ApiError).status).toBe(400);
    expect((e as ApiError).coded?.code).toBe("E2020");
    expect((e as ApiError).coded?.ref).toBe("7KQ-4F2");
  });

  it.each(CALLS)("%s: a 422 detail array becomes sentences, not JSON", async (_name, call) => {
    stubFetch({
      status: 422,
      body: { detail: [{ loc: ["body", "file"], msg: "Field required", type: "missing" }] },
    });
    const e = await failure(call);
    expect(messageOf(e)).toBe("file: Field required.");
    expect(e).toBeInstanceOf(ApiError);
    expect((e as ApiError).status).toBe(422);
  });
});

describe("a key the server rejects is dropped, as on every other endpoint", () => {
  let lost: string[] = [];
  const onLost = (event: Event) => {
    lost.push(String((event as CustomEvent).detail));
  };

  beforeEach(() => {
    lost = [];
    setApiKey("stored-key");
    window.addEventListener(AUTH_LOST_EVENT, onLost);
  });

  afterEach(() => {
    window.removeEventListener(AUTH_LOST_EVENT, onLost);
  });

  it.each([...CALLS, SHARED_PATH_CONTROL])("%s: a 401 clears the stored key and announces it", async (_name, call) => {
    stubFetch({ status: 401, body: { detail: "Invalid API key" } });
    const e = await failure(call);
    expect(hasStoredApiKey()).toBe(false);
    expect(lost).toEqual(["Invalid API key"]);
    expect(e).toBeInstanceOf(ApiError);
    expect((e as ApiError).status).toBe(401);
    expect(messageOf(e)).toBe("Invalid API key");
  });

  it("uploadStructures: the SSO shared-key 403 is a rejected key too", async () => {
    const detail = "Enterprise SSO is enabled. Use a per-user API key, not the shared one.";
    stubFetch({ status: 403, body: { detail } });
    await failure(() => api.uploadStructures("S", file()));
    expect(hasStoredApiKey()).toBe(false);
    expect(lost).toEqual([detail]);
  });

  // The other direction: without these, the rows above would pass for a method
  // that clears the key on every failure.
  it.each(CALLS)("%s: a 400 leaves the stored key alone", async (_name, call) => {
    stubFetch({ status: 400, body: { detail: "Empty upload" } });
    await failure(call);
    expect(hasStoredApiKey()).toBe(true);
    expect(lost).toEqual([]);
  });

  it("runBenchmark: a per-endpoint 403 (E5003) leaves the stored key alone", async () => {
    stubFetch({
      status: 403,
      body: { code: "E5003", title: "This feature needs a higher tier", hint: "See the Help menu.", ref: "AAA-111" },
    });
    await failure(() => api.runBenchmark("S", { mode: "demo" }));
    expect(hasStoredApiKey()).toBe(true);
    expect(lost).toEqual([]);
  });
});

describe("the multipart request itself is unchanged (guards)", () => {
  it.each(CALLS)("%s: posts a FormData body with the key and no JSON content type", async (_name, call, path) => {
    setApiKey("stored-key");
    const fetchMock = stubFetch({ status: 200, body: { ok: true } });
    expect(await call()).toEqual({ ok: true });
    expect(fetchMock.mock.calls).toHaveLength(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url).endsWith(path)).toBe(true);
    expect(init?.method).toBe("POST");
    expect(init?.body instanceof FormData).toBe(true);
    const headers = new Headers(init?.headers);
    expect(headers.has("Content-Type")).toBe(false);
    expect(headers.get("X-API-Key")).toBe("stored-key");
  });
});
