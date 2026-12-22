import { open } from "@tauri-apps/plugin-dialog";
import { useEffect, useState } from "react";
import { engineCall } from "./engine";
import { Profile } from "./settings";
import { useT } from "./i18n";
import { Icon, Switch } from "./ui";

interface AgentSettings {
  folders: string[];
  allow_write: boolean;
  allow_without_terms: boolean;
  profile: string | null;
}

interface AgentGuide {
  prompt: string;
  mcp: { json: string };
  read_deny: { json: string; count: number; skipped: string[] };
}

/**
 * Ajan erişimi: yapay zekâ ajanının komut satırıyla hangi klasörlerde çalışabileceği. Ajan okuma
 * sonucunu yalnızca maskeli görür; yazma ayrıca açılmadıkça yapılmaz ve her zaman yeni dosyaya yazar. Değişiklik
 * hemen kaydedilir (kural takımlarının Kaydet düğmesinden bağımsız).
 */
export function AgentPanel({ profiles, vaultExists }: { profiles: Profile[]; vaultExists: boolean }) {
  const t = useT();
  const [cfg, setCfg] = useState<AgentSettings | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState<"guide" | "mcp" | "deny" | null>(null);
  const [deny, setDeny] = useState<AgentGuide["read_deny"] | null>(null);

  useEffect(() => {
    engineCall<AgentSettings>("agent.get").then(setCfg).catch((e) => setError(String(e)));
  }, []);

  // Okuma yasağı kaydedilmiş klasör listesinden üretilir; liste her kaydedildiğinde yenilenir.
  useEffect(() => {
    if (!cfg) return;
    let current = true;
    engineCall<AgentGuide>("agent.guide")
      .then((g) => current && setDeny(g.read_deny))
      .catch((e) => current && setError(String(e)));
    return () => {
      current = false;
    };
  }, [cfg]);

  async function update(patch: Partial<AgentSettings>) {
    if (!cfg) return;
    try {
      setCfg(await engineCall<AgentSettings>("agent.save", { ...cfg, ...patch }));
      setError(null);
    } catch (e) {
      setError(String(e));
    }
  }

  async function addFolder() {
    const path = await open({ multiple: false, directory: true });
    if (typeof path === "string" && cfg && !cfg.folders.includes(path)) update({ folders: [...cfg.folders, path] });
  }

  async function copy(what: "guide" | "mcp" | "deny") {
    try {
      const guide = await engineCall<AgentGuide>("agent.guide");
      if (what === "deny" && !guide.read_deny.count) return setDeny(guide.read_deny);
      await navigator.clipboard.writeText({ guide: guide.prompt, mcp: guide.mcp.json, deny: guide.read_deny.json }[what]);
      setCopied(what);
      setError(null);
      setTimeout(() => setCopied(null), 3000);
    } catch (e) {
      setError(String(e));
    }
  }

  if (!cfg) return error ? <p className="field-error">{t(error)}</p> : null;
  return (
    <div className="agent-panel">
      {error && <p className="field-error">{t(error)}</p>}
      {cfg.folders.length === 0 ? (
        <p className="hint">{t("Henüz izinli klasör yok; ajan komutu hiçbir dosyayı okumaz.")}</p>
      ) : (
        <div className="allow-list">
          <ul>
            {cfg.folders.map((f) => (
              <li key={f}>
                <Icon name="folder" size={14} />
                <span className="mono">{f}</span>
                <span />
                <button className="link-btn subtle" onClick={() => update({ folders: cfg.folders.filter((x) => x !== f) })}>
                  {t("Kaldır")}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
      <button className="btn small" onClick={addFolder}>
        <Icon name="plus" size={14} /> {t("Klasör ekle")}
      </button>

      <div className="agent-row">
        <Switch checked={cfg.allow_write} onChange={(v) => update({ allow_write: v })} label={t("Ajan maskeli kopya yazabilsin")} />
        <span>
          <b>{t("Maskeli kopya yazabilsin")}</b>
          <small>{t("Her zaman yeni dosyaya yazılır; var olan dosyanın üzerine yazılmaz, kaynak belgeye dokunulmaz.")}</small>
        </span>
      </div>
      {vaultExists && (
        <div className="agent-row">
          <Switch
            checked={cfg.allow_without_terms}
            onChange={(v) => update({ allow_without_terms: v })}
            label={t("Özel ifadeler olmadan çalışabilsin")}
          />
          <span>
            <b>{t("Özel ifadeler olmadan çalışabilsin")}</b>
            <small>
              {t("Ajan komutu şifreli kasayı açamaz; kasadaki kişi, müşteri ve proje adları ajan çıktısında maskelenmez. Bu kapalıyken ajan hiç çalışmaz. Takma ad yöntemi kullanan kural takımı ajanla kullanılamaz.")}
            </small>
          </span>
        </div>
      )}
      <label className="agent-row">
        <span>
          <b>{t("Ajanın kural takımı")}</b>
          <small>{t("Üst sınırdır: ajan yalnızca bu takımı ya da daha sıkısını kullanabilir.")}</small>
        </span>
        <select value={cfg.profile ?? ""} onChange={(e) => update({ profile: e.target.value || null })}>
          <option value="">{t("Şu an kullanılan")}</option>
          {profiles.map((p) => (
            <option key={p.id} value={p.id}>
              {t(p.name)}
            </option>
          ))}
        </select>
      </label>
      <div className="agent-row">
        <button className="btn small" onClick={() => copy("guide")}>
          <Icon name="copy" size={14} /> {t("Ajan yönergesini kopyala")}
        </button>
        <span>
          <small>
            {copied === "guide"
              ? t("Kopyalandı. Ajanın talimat dosyasına (CLAUDE.md, AGENTS.md) yapıştırın.")
              : t("Ajana BulutBelge'yi nasıl kullanacağını anlatan hazır metni panoya alır.")}
          </small>
        </span>
      </div>
      <div className="agent-row">
        <button className="btn small" onClick={() => copy("mcp")}>
          <Icon name="copy" size={14} /> {t("MCP ayarını kopyala")}
        </button>
        <span>
          <small>
            {copied === "mcp"
              ? t("Kopyalandı. Ajan aracının MCP ayar dosyasına (ör. .cursor/mcp.json) ekleyin.")
              : t("Ajan aracının BulutBelge'yi yerel MCP sunucusu olarak başlatması için hazır ayarı (JSON) panoya alır.")}
          </small>
        </span>
      </div>
      <div className="agent-row">
        <button className="btn small" onClick={() => copy("deny")} disabled={!deny?.count}>
          <Icon name="copy" size={14} /> {t("Okuma yasağını kopyala")}
        </button>
        <span>
          <small>
            {copied === "deny"
              ? t("Kopyalandı. ~/.claude/settings.json dosyasındaki permissions.deny listesine ekleyin; dosyanın yerine yapıştırmayın.")
              : t("Claude Code için: izinli klasörlerde alışılmış okuma yollarını kapatan metni panoya alır. ~/.claude/settings.json dosyasındaki permissions.deny listesine eklenir, dosyanın yerine yapıştırılmaz. Klasör listesi değişince yeniden kopyalayın.")}
          </small>
          <small>{t("O klasörlerde düzenlemeyi de kapatır. Tam engel değildir: betikle okumayı kapatmaz.")}</small>
          {deny && deny.skipped.length > 0 && (
            <small>
              {t("{n} klasör için satır üretilemedi (ağ yolu ya da yolda * ? [ ] ! gibi özel karakter); bu klasörlerde doğrudan okuma açık kalır.", {
                n: deny.skipped.length,
              })}
            </small>
          )}
        </span>
      </div>
      <p className="hint">
        {t("Komut ve ajana verilecek hazır yönerge:")} <code>bulutbelge kilavuz</code> · <code>bulutbelge.com/ajan.html</code>.{" "}
        {t("Ajanın her çağrısı işlem günlüğüne “Ajan” olarak yazılır.")}
      </p>
    </div>
  );
}
