/**
 * Saving files the API sends (CSV exports). The filename comes from the server's
 * `Content-Disposition` header so it matches what support sees in the logs.
 */

/** Characters a filename must not carry (paths, Windows reserved). */
const UNSAFE_FILENAME = /[\\/:*?"<>|]/g;

function cleanFilename(name: string): string | null {
  // Control characters (code < 32 or DEL) become "_" too.
  const visible = Array.from(name, (ch) => {
    const code = ch.charCodeAt(0);
    return code < 32 || code === 127 ? "_" : ch;
  }).join("");
  const cleaned = visible.replace(UNSAFE_FILENAME, "_").trim().replace(/^\.+/, "");
  return cleaned ? cleaned.slice(0, 200) : null;
}

/**
 * Filename from a `Content-Disposition` header: RFC 5987 `filename*=UTF-8''…` wins over
 * plain `filename="…"` / `filename=…`. Path parts and unsafe characters are stripped.
 * Null when the header is missing or has no usable name.
 */
export function filenameFromContentDisposition(header: string | null | undefined): string | null {
  if (!header) return null;

  const star = /filename\*\s*=\s*([^;]+)/i.exec(header);
  if (star) {
    const raw = star[1].trim().replace(/^"(.*)"$/, "$1");
    const m = /^([\w!#$%&+^`{}~-]+)'[^']*'(.*)$/.exec(raw);
    const encoded = m ? m[2] : raw;
    try {
      const decoded = decodeURIComponent(encoded);
      const name = cleanFilename(decoded.split(/[\\/]/).pop() ?? "");
      if (name) return name;
    } catch {
      /* bad percent-encoding — fall back to the plain filename */
    }
  }

  const quoted = /filename\s*=\s*"((?:[^"\\]|\\.)*)"/i.exec(header);
  const plain = quoted ? quoted[1].replace(/\\(.)/g, "$1") : /filename\s*=\s*([^;]+)/i.exec(header)?.[1];
  if (!plain) return null;
  return cleanFilename(plain.trim().split(/[\\/]/).pop() ?? "");
}

/** Hand a blob to the browser as a download. */
export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.rel = "noopener";
  a.style.display = "none";
  document.body.appendChild(a);
  a.click();
  a.remove();
  // Some browsers start the download after the click returns; free the URL a bit later.
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
