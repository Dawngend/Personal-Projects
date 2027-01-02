import { afterEach, expect, it, vi } from "vitest";
import { api } from "@/lib/api";

afterEach(() => vi.unstubAllGlobals());

it("sends each file in its own request and returns them in order", async () => {
  const requests: string[][] = [];
  vi.stubGlobal("fetch", async (_url: string, init: { body: FormData }) => {
    const names = init.body.getAll("files").map((file) => (file instanceof File ? file.name : ""));
    requests.push(names);
    const items = names.map((name) => ({
      id: `mod_${name}`,
      filename: name,
      mediaType: "application/pdf",
      sizeBytes: 3,
      contentHash: `sha256:${name}`,
      extractionStatus: "pending",
    }));
    return Response.json({ items }, { status: 201 });
  });

  const uploaded = await api.uploadModules([new File(["a"], "a.pdf"), new File(["b"], "b.pdf")]);

  expect(requests).toEqual([["a.pdf"], ["b.pdf"]]);
  expect(uploaded.map((item) => item.filename)).toEqual(["a.pdf", "b.pdf"]);
});

it("stops at the first file that fails", async () => {
  const fetchMock = vi.fn(async () =>
    Response.json({ error: { message: "File is too large" } }, { status: 413 }),
  );
  vi.stubGlobal("fetch", fetchMock);

  await expect(
    api.uploadModules([new File(["a"], "a.pdf"), new File(["b"], "b.pdf")]),
  ).rejects.toThrow("File is too large");
  expect(fetchMock).toHaveBeenCalledTimes(1);
});
