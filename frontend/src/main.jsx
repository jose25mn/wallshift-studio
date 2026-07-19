import React, { useEffect, useMemo, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Download,
  FolderDown,
  ImageUp,
  Maximize2,
  Monitor,
  Moon,
  Paintbrush,
  RefreshCw,
  RotateCcw,
  RotateCw,
  Sparkles,
  Sun,
  Upload,
  Wallpaper,
  X,
} from "lucide-react";
import "./styles.css";

const API =
  window.location.port === "5173"
    ? "http://127.0.0.1:8765"
    : window.location.origin;
const UPSCALER_MODELS = [
  { value: "realesr-animevideov3", label: "animevideov3" },
  { value: "realesrgan-x4plus-anime", label: "x4plus anime" },
  { value: "realesrgan-x4plus", label: "x4plus geral" },
];

function App() {
  const [status, setStatus] = useState(null);
  const [monitors, setMonitors] = useState([]);
  const [fits, setFits] = useState({});
  const [selectedMonitors, setSelectedMonitors] = useState({});
  const [source, setSource] = useState(null);
  const [batchSources, setBatchSources] = useState([]);
  const [batchResult, setBatchResult] = useState(null);
  const [boardResult, setBoardResult] = useState(null);
  const [boardPreview, setBoardPreview] = useState(null);
  const [rotation, setRotation] = useState(0);
  const [url, setUrl] = useState("");
  const [rendered, setRendered] = useState(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [darkMode, setDarkMode] = useState(() => localStorage.getItem("theme") === "dark");
  const [previewOpen, setPreviewOpen] = useState(false);
  const [upscalerSettings, setUpscalerSettings] = useState({
    upscaler: "realesrgan",
    upscaler_model: "realesr-animevideov3",
    upscaler_scale: 4,
    upscaler_tile: 256,
  });

  useEffect(() => {
    refresh();
  }, []);

  useEffect(() => {
    document.documentElement.dataset.theme = darkMode ? "dark" : "light";
    localStorage.setItem("theme", darkMode ? "dark" : "light");
  }, [darkMode]);

  const targetPayload = useMemo(
    () =>
      monitors
        .filter((monitor) => selectedMonitors[monitor.id])
        .map((monitor) => ({
          monitor_id: monitor.id,
          fit: fits[monitor.id] || "contain",
        })),
    [monitors, fits, selectedMonitors],
  );

  const selectedCount = targetPayload.length;

  async function refresh() {
    await run("Atualizando monitores", async () => {
      const [statusResponse, monitorResponse] = await Promise.all([
        apiFetch("/api/status"),
        apiFetch("/api/monitors"),
      ]);
      const nextStatus = await statusResponse.json();
      const nextMonitors = await monitorResponse.json();
      setStatus(nextStatus);
      setUpscalerSettings({
        upscaler: nextStatus.upscaler || "realesrgan",
        upscaler_model: nextStatus.upscaler_model || "realesr-animevideov3",
        upscaler_scale: nextStatus.upscaler_scale || 4,
        upscaler_tile: nextStatus.upscaler_tile ?? 256,
      });
      setMonitors(nextMonitors);
      setFits((current) => {
        const next = { ...current };
        for (const monitor of nextMonitors) {
          next[monitor.id] = next[monitor.id] || "contain";
        }
        return next;
      });
      setSelectedMonitors((current) => {
        const next = { ...current };
        for (const monitor of nextMonitors) {
          next[monitor.id] = next[monitor.id] ?? true;
        }
        return next;
      });
    });
  }

  async function uploadFile(event) {
    const file = event.target.files?.[0];
    if (!file) return;

    await run("Enviando imagem", async () => {
      const form = new FormData();
      form.append("file", file);
      const response = await apiFetch("/api/upload", {
        method: "POST",
        body: form,
      });
      setSource(await response.json());
      setRotation(0);
      setRendered(null);
    });
  }

  async function uploadBatch(event) {
    const files = Array.from(event.target.files || []);
    if (files.length === 0) return;

    await run(`Enviando ${files.length} imagem(ns)`, async () => {
      const form = new FormData();
      for (const file of files) {
        form.append("files", file);
      }
      const response = await apiFetch("/api/upload-batch", {
        method: "POST",
        body: form,
      });
      const body = await response.json();
      setBatchSources(body.uploaded || []);
      setBatchResult(null);
      if (!source && body.uploaded?.[0]) {
        setSource(body.uploaded[0]);
      }
    });
  }

  async function downloadUrl() {
    if (!url.trim()) return;
    await run("Baixando imagem", async () => {
      const response = await apiFetch("/api/download", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: url.trim() }),
      });
      setSource(await response.json());
      setRotation(0);
      setRendered(null);
    });
  }

  async function renderWallpaper(shouldApply = false) {
    if (!source) return;
    if (selectedCount === 0) {
      setError("Selecione pelo menos um monitor.");
      return;
    }
    await run(shouldApply ? "Gerando e aplicando" : "Gerando wallpaper", async () => {
      const response = await apiFetch("/api/render", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          source_path: source.path,
          targets: targetPayload,
          rotation,
          apply: shouldApply,
        }),
      });
      setRendered(await response.json());
    });
  }

  async function applyWallpaper() {
    if (!rendered?.generated?.length) return;
    await run("Aplicando wallpaper", async () => {
      await apiFetch("/api/apply-generated", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          items: rendered.generated.map((item) => ({
            monitor_id: item.monitor_id,
            path: item.path,
          })),
        }),
      });
    });
  }

  async function saveToDownloads() {
    if (!rendered?.generated?.length) return;
    await run("Salvando em Downloads", async () => {
      const response = await apiFetch("/api/save-generated-downloads", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          paths: rendered.generated.map((item) => item.path),
          folder_name: rendered.source?.name?.replace(/\.[^.]+$/, "") || "wallpaper",
        }),
      });
      const saved = await response.json();
      setRendered((current) => ({ ...current, saved }));
    });
  }

  async function saveBatchToDownloads() {
    if (batchSources.length === 0) return;
    if (selectedCount === 0) {
      setError("Selecione pelo menos um monitor.");
      return;
    }

    await run("Gerando lote em Downloads", async () => {
      const response = await apiFetch("/api/batch-render-downloads", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          source_paths: batchSources.map((item) => item.path),
          targets: targetPayload,
          rotation,
        }),
      });
      setBatchResult(await response.json());
    });
  }

  async function exportPinterestBoard() {
    if (!url.trim()) return;
    await run("Baixando pasta do Pinterest", async () => {
      const response = await apiFetch("/api/pinterest-board-export", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url: url.trim(),
          rotation,
          limit: 500,
          use_session: true,
          max_scrolls: 180,
        }),
      });
      setBoardResult(await response.json());
    });
  }

  async function openPinterestLogin() {
    if (!url.trim()) return;
    await run("Abrindo sessao do Pinterest", async () => {
      const response = await apiFetch("/api/pinterest-login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: url.trim() }),
      });
      const body = await response.json();
      setBoardPreview({
        count: 0,
        urls: [],
        message: `Sessao aberta no ${body.browser || "navegador"}. Faca login e volte aqui para verificar/exportar. Perfil: ${body.profile}`,
      });
    });
  }

  async function previewPinterestBoard() {
    if (!url.trim()) return;
    await run("Verificando board do Pinterest", async () => {
      const response = await apiFetch("/api/pinterest-board-preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url: url.trim(),
          limit: 500,
          use_session: true,
          max_scrolls: 180,
        }),
      });
      setBoardPreview(await response.json());
    });
  }

  async function saveUpscalerSettings() {
    await run("Salvando motor", async () => {
      const response = await apiFetch("/api/upscaler-settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(upscalerSettings),
      });
      const body = await response.json();
      setStatus((current) => ({ ...current, ...body }));
    });
  }

  async function run(label, action) {
    setBusy(label);
    setError("");
    try {
      await action();
    } catch (err) {
      setError(err.message || String(err));
    } finally {
      setBusy("");
    }
  }

  function rotateLeft() {
    setRotation((current) => (current + 270) % 360);
  }

  function rotateRight() {
    setRotation((current) => (current + 90) % 360);
  }

  function rotateHalfTurn() {
    setRotation((current) => (current + 180) % 360);
  }

  function selectAllMonitors(selected) {
    setSelectedMonitors(
      Object.fromEntries(monitors.map((monitor) => [monitor.id, selected])),
    );
  }

  function selectPrimaryMonitor() {
    setSelectedMonitors(
      Object.fromEntries(monitors.map((monitor) => [monitor.id, monitor.primary])),
    );
  }

  return (
    <main className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <Sparkles size={21} />
          <div>
            <h1>WallShift Studio</h1>
            <p>Upscale e wallpaper por monitor</p>
          </div>
        </div>

        <section className="panel">
          <div className="panel-title">
            <ImageUp size={17} />
            <span>Imagem</span>
          </div>
          <label className="file-button">
            <Upload size={18} />
            <span>Enviar arquivo</span>
            <input type="file" accept="image/*" onChange={uploadFile} />
          </label>
          <label className="file-button secondary-file-button">
            <FolderDown size={18} />
            <span>Pasta/lote</span>
            <input
              type="file"
              accept="image/*"
              multiple
              webkitdirectory=""
              directory=""
              onChange={uploadBatch}
            />
          </label>
          <div className="url-row">
            <input
              value={url}
              onChange={(event) => setUrl(event.target.value)}
              placeholder="https://..."
            />
            <button className="icon-button" onClick={downloadUrl} title="Baixar URL">
              <Download size={18} />
            </button>
          </div>
          <button className="file-button secondary-file-button" onClick={previewPinterestBoard}>
            <Sparkles size={18} />
            <span>Verificar board</span>
          </button>
          <button className="file-button secondary-file-button" onClick={openPinterestLogin}>
            <Monitor size={18} />
            <span>Sessao {status?.pinterest_browser?.browser || "Pinterest"}</span>
          </button>
          <button className="file-button secondary-file-button" onClick={exportPinterestBoard}>
            <FolderDown size={18} />
            <span>Board Pinterest</span>
          </button>
          {source && <p className="source-name">{source.name}</p>}
          {source && (
            <div className="source-preview">
              <img
                src={`${API}${source.url}`}
                alt="Imagem selecionada"
                style={{ transform: `rotate(${rotation}deg)` }}
              />
              <button
                className="preview-expand"
                onClick={() => setPreviewOpen(true)}
                title="Ampliar preview"
              >
                <Maximize2 size={17} />
              </button>
            </div>
          )}
          {source && (
            <div className="rotation-tools">
              <button
                className="ghost-button"
                onClick={rotateLeft}
                title="Girar para esquerda"
              >
                <RotateCcw size={18} />
              </button>
              <button
                className="ghost-button"
                onClick={rotateHalfTurn}
                title="Girar 180 graus"
              >
                <span>180</span>
              </button>
              <button
                className="ghost-button"
                onClick={rotateRight}
                title="Girar para direita"
              >
                <RotateCw size={18} />
              </button>
              <span>{rotation} graus</span>
            </div>
          )}
          {batchSources.length > 0 && (
            <div className="batch-box">
              <div>
                <strong>{batchSources.length}</strong>
                <span> imagem(ns) no lote</span>
              </div>
              <button
                className="primary-button"
                onClick={saveBatchToDownloads}
                disabled={selectedCount === 0 || Boolean(busy)}
              >
                <FolderDown size={17} />
                <span>Salvar lote</span>
              </button>
              {batchResult && <p>Salvo em {batchResult.folder}</p>}
            </div>
          )}
          {boardResult && (
            <div className="batch-box">
              <div>
                <strong>{boardResult.downloaded}</strong>
                <span> imagem(ns) exportadas do Pinterest</span>
              </div>
              <p>{boardResult.folder}</p>
            </div>
          )}
          {boardPreview && (
            <div className="batch-box">
              <div>
                <strong>{boardPreview.count}</strong>
                <span> imagem(ns) unica(s) capturada(s) da pasta</span>
              </div>
              <p>
                {boardPreview.message ||
                  "Se esse numero estiver baixo, abra a sessao do navegador, faca login e verifique de novo."}
              </p>
            </div>
          )}
        </section>

        <section className="panel">
          <div className="panel-title">
            <Paintbrush size={17} />
            <span>Motor</span>
          </div>
          <div className="settings-grid">
            <label>
              <span>Upscaler</span>
              <select
                value={upscalerSettings.upscaler}
                onChange={(event) =>
                  setUpscalerSettings((current) => ({
                    ...current,
                    upscaler: event.target.value,
                  }))
                }
              >
                <option value="realesrgan">Real-ESRGAN</option>
                <option value="none">Desligado</option>
              </select>
            </label>
            <label>
              <span>Modelo</span>
              <select
                value={upscalerSettings.upscaler_model}
                onChange={(event) =>
                  setUpscalerSettings((current) => ({
                    ...current,
                    upscaler_model: event.target.value,
                  }))
                }
              >
                {UPSCALER_MODELS.map((model) => (
                  <option key={model.value} value={model.value}>
                    {model.label}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <span>Escala</span>
              <select
                value={upscalerSettings.upscaler_scale}
                onChange={(event) =>
                  setUpscalerSettings((current) => ({
                    ...current,
                    upscaler_scale: Number(event.target.value),
                  }))
                }
              >
                <option value={2}>2x</option>
                <option value={4}>4x</option>
              </select>
            </label>
            <label>
              <span>Tile</span>
              <select
                value={upscalerSettings.upscaler_tile}
                onChange={(event) =>
                  setUpscalerSettings((current) => ({
                    ...current,
                    upscaler_tile: Number(event.target.value),
                  }))
                }
              >
                <option value={256}>256</option>
                <option value={512}>512</option>
                <option value={0}>Sem tile</option>
              </select>
            </label>
            <button className="primary-button" onClick={saveUpscalerSettings} disabled={Boolean(busy)}>
              <Paintbrush size={17} />
              <span>Salvar motor</span>
            </button>
          </div>
          <dl className="spec-list">
            <div>
              <dt>Upscaler</dt>
              <dd>{status?.upscaler || "-"}</dd>
            </div>
            <div>
              <dt>Modelo</dt>
              <dd>{status?.upscaler_model || "-"}</dd>
            </div>
            <div>
              <dt>Escala</dt>
              <dd>{status?.upscaler_scale ? `${status.upscaler_scale}x` : "-"}</dd>
            </div>
            <div>
              <dt>Tile</dt>
              <dd>{status?.upscaler_tile === 0 ? "sem tile" : status?.upscaler_tile || "-"}</dd>
            </div>
            <div>
              <dt>API</dt>
              <dd>{status?.api_version || "-"}</dd>
            </div>
          </dl>
        </section>
      </aside>

      <section className="workspace">
        <header className="toolbar">
          <div>
            <h2>Monitores detectados</h2>
            <p>
              {selectedCount} de {monitors.length} tela(s) selecionada(s) · API {API}
            </p>
          </div>
          <div className="actions">
            <button className="ghost-button" onClick={() => setDarkMode((current) => !current)}>
              {darkMode ? <Sun size={18} /> : <Moon size={18} />}
              <span>{darkMode ? "Claro" : "Escuro"}</span>
            </button>
            <button className="ghost-button" onClick={() => selectAllMonitors(true)} disabled={Boolean(busy)}>
              <span>Todos</span>
            </button>
            <button className="ghost-button" onClick={selectPrimaryMonitor} disabled={Boolean(busy)}>
              <span>Principal</span>
            </button>
            <button className="ghost-button" onClick={() => selectAllMonitors(false)} disabled={Boolean(busy)}>
              <span>Nenhum</span>
            </button>
            <button className="ghost-button" onClick={refresh} disabled={Boolean(busy)}>
              <RefreshCw size={18} />
              <span>Atualizar</span>
            </button>
            <button
              className="primary-button"
              onClick={() => renderWallpaper(false)}
              disabled={!source || selectedCount === 0 || Boolean(busy)}
            >
              <Sparkles size={18} />
              <span>Gerar</span>
            </button>
            <button
              className="danger-button"
              onClick={() => renderWallpaper(true)}
              disabled={!source || selectedCount === 0 || Boolean(busy)}
            >
              <Wallpaper size={18} />
              <span>Gerar e aplicar</span>
            </button>
          </div>
        </header>

        {busy && <div className="status-line">{busy}...</div>}
        {error && <div className="error-line">{error}</div>}

        <div className="monitor-grid">
          {monitors.map((monitor) => (
            <article
              className={`monitor-card ${selectedMonitors[monitor.id] ? "" : "disabled-card"}`}
              key={monitor.id}
            >
              <div className="monitor-head">
                <Monitor size={19} />
                <div>
                  <h3>{monitor.name}</h3>
                  <p>
                    {monitor.width}x{monitor.height}
                    {monitor.primary ? " · principal" : ""}
                  </p>
                </div>
              </div>
              <label className="monitor-toggle">
                <input
                  type="checkbox"
                  checked={Boolean(selectedMonitors[monitor.id])}
                  onChange={(event) =>
                    setSelectedMonitors((current) => ({
                      ...current,
                      [monitor.id]: event.target.checked,
                    }))
                  }
                />
                <span>Usar neste monitor</span>
              </label>
              <div className="display-ratio" style={{ aspectRatio: `${monitor.width}/${monitor.height}` }}>
                <span>{monitor.id}</span>
              </div>
              <div className="segmented">
                {["contain", "cover", "stretch"].map((fit) => (
                  <button
                    key={fit}
                    className={fits[monitor.id] === fit ? "active" : ""}
                    onClick={() => setFits((current) => ({ ...current, [monitor.id]: fit }))}
                  >
                    {fit}
                  </button>
                ))}
              </div>
            </article>
          ))}
        </div>

        {rendered && (
          <section className="result-area">
            <div className="result-header">
              <div>
                <h2>Wallpaper pronto</h2>
                <p>
                  {rendered.upscaled ? "Com upscale neural" : "Sem upscale neural"} ·{" "}
                  {rendered.virtual_size?.join("x")} · rotacao {rendered.rotation} graus
                </p>
              </div>
              <button className="primary-button" onClick={applyWallpaper} disabled={Boolean(busy)}>
                <Wallpaper size={18} />
                <span>Aplicar</span>
              </button>
              <button className="ghost-button" onClick={saveToDownloads} disabled={Boolean(busy)}>
                <FolderDown size={18} />
                <span>Salvar separados</span>
              </button>
            </div>
            <img className="preview" src={`${API}${rendered.combined.url}`} alt="Wallpaper combinado" />
            <div className="result-list">
              {rendered.saved && (
                <span className="saved-pill">
                  Salvo: {rendered.saved.count || 1} arquivo(s) em Downloads
                </span>
              )}
              {rendered.generated.map((item) => (
                <a key={item.path} href={`${API}${item.url}`} target="_blank" rel="noreferrer">
                  {item.monitor_name} · {item.size.join("x")}
                </a>
              ))}
            </div>
          </section>
        )}
      </section>
      {previewOpen && source && (
        <div className="modal-backdrop" onClick={() => setPreviewOpen(false)}>
          <div className="image-modal" onClick={(event) => event.stopPropagation()}>
            <div className="modal-tools">
              <button className="ghost-button" onClick={rotateLeft} title="Girar para esquerda">
                <RotateCcw size={19} />
              </button>
              <button className="ghost-button" onClick={rotateHalfTurn} title="Girar 180 graus">
                <span>180</span>
              </button>
              <button className="ghost-button" onClick={rotateRight} title="Girar para direita">
                <RotateCw size={19} />
              </button>
              <span>{rotation} graus</span>
            </div>
            <button className="modal-close" onClick={() => setPreviewOpen(false)} title="Fechar">
              <X size={20} />
            </button>
            <img
              src={`${API}${source.url}`}
              alt="Preview ampliado"
              style={{ transform: `rotate(${rotation}deg)` }}
            />
          </div>
        </div>
      )}
    </main>
  );
}

async function apiFetch(path, options) {
  let response;
  try {
    response = await fetch(`${API}${path}`, options);
  } catch (err) {
    throw new Error(
      `Nao consegui falar com a API em ${API}. Abra pelo start-web.bat ou use http://127.0.0.1:8765.`,
    );
  }

  if (!response.ok) {
    let detail = "";
    try {
      const body = await response.clone().json();
      detail = body.detail || body.message || JSON.stringify(body);
    } catch {
      detail = await response.text();
    }
    const method = options?.method || "GET";
    throw new Error(`${method} ${path} -> API ${response.status}: ${detail || response.statusText}`);
  }
  return response;
}

createRoot(document.getElementById("root")).render(<App />);
