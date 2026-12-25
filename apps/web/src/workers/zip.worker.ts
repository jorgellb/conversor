/// <reference lib="webworker" />
// crear-zip (D-470): lee, comprime y cifra fuera de la página. Los archivos llegan por referencia, sin copiarlos en memoria.
import { makeZip, UnreadableFile, type ZipSource } from "@conversor/client-tools/zip";

export type ZipRequest = { sources: ZipSource[]; password: string };
export type ZipReply = { progress: number } | { zip: Blob } | { unreadable: string } | { failed: true };

const reply = (message: ZipReply) => self.postMessage(message);

self.onmessage = async ({ data }: MessageEvent<ZipRequest>) => {
  let last = 0;
  try {
    const zip = await makeZip(data.sources, {
      password: data.password || undefined,
      onProgress: (done, total) => {
        const now = performance.now();
        if (now - last < 100) return;
        last = now;
        reply({ progress: total ? done / total : 0 });
      },
    });
    reply({ zip });
  } catch (err) {
    reply(err instanceof UnreadableFile ? { unreadable: err.message } : { failed: true });
  }
};
