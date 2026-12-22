import type { PdfFinding } from "./engine";

/**
 * Metin Yapıştır'da eleme değere göredir: bir geçişi açık bırakmak, yazılışı farklı olsa da aynı değerin
 * bütün geçişlerini açık bırakır. Tek başına geçen soyad, geldiği tam adların hepsi açıksa kendiliğinden
 * açılır; aynı soyadı taşıyan maskeli biri varsa maskeli kalır. Kural sunucudakiyle aynıdır (çekirdek
 * paste.expand_excluded).
 */
type Item = Pick<PdfFinding, "id" | "value" | "value_key" | "sources">;

export const keyOf = (f: Item) => f.value_key ?? f.value;

/** Kullanıcı dokunmasaydı bulgu açık mı kalırdı. Soyad yalnızca kaynağına bakar: tam adların hepsi açıksa açık. */
function openByDefault<T extends Item>(f: T, defaultOff: (f: T) => boolean, hiddenNames: Set<string>): boolean {
  return f.sources?.length ? f.sources.every((k) => !hiddenNames.has(k)) : defaultOff(f);
}

function hiddenNameKeys<T extends Item>(findings: T[], defaultOff: (f: T) => boolean, on: Set<string>, off: Set<string>): Set<string> {
  return new Set(
    findings.filter((f) => !f.sources?.length && !off.has(keyOf(f)) && (!defaultOff(f) || on.has(keyOf(f)))).map(keyOf),
  );
}

export function excludedIds<T extends Item>(findings: T[], defaultOff: (f: T) => boolean, on: Set<string>, off: Set<string>): Set<string> {
  const hidden = hiddenNameKeys(findings, defaultOff, on, off);
  return new Set(
    findings
      .filter((f) => off.has(keyOf(f)) || (openByDefault(f, defaultOff, hidden) && !on.has(keyOf(f))))
      .map((f) => f.id),
  );
}

/** Kullanıcının seçimi (varsayılanın tersine çevrilen anahtarlar), `items` maskelenince ya da açılınca. */
export function nextSelection<T extends Item>(
  items: T[],
  hide: boolean,
  findings: T[],
  defaultOff: (f: T) => boolean,
  userOn: Set<string>,
  userOff: Set<string>,
): { on: Set<string>; off: Set<string> } {
  const on = new Set(userOn);
  const off = new Set(userOff);
  const hidden = hiddenNameKeys(findings, defaultOff, userOn, userOff);
  const keys = new Set(items.map(keyOf));
  for (const k of keys) {
    on.delete(k);
    off.delete(k);
  }
  // Aynı anahtarın bir geçişi emin olunan, öteki olunmayan bulgu olabilir: karar anahtarın bütün geçişlerine bakar.
  for (const f of findings) {
    const k = keyOf(f);
    if (!keys.has(k)) continue;
    const open = openByDefault(f, defaultOff, hidden);
    if (hide && open) on.add(k);
    if (!hide && !open) off.add(k);
  }
  return { on, off };
}
