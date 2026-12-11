import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { Activity, ArrowDownToLine, Ban, Battery, Check, ChevronRight, CircleHelp, CloudDownload, FileClock, HardDrive, KeyRound, ListPlus, LoaderCircle, LockKeyhole, LogOut, Moon, Play, RefreshCw, Save, Search, Settings2, Shield, ShieldCheck, Sun, TerminalSquare, Trash2, Upload, Users, UserRoundCog, X } from "lucide-react";
import { useTMPAuth } from "@/lib/tmp-auth";
import TMPAccountSecurity from "@/components/TMPAccountSecurity";
import "./TMPMinecraft.css";

type Tab = "overview" | "players" | "plugins" | "console" | "logs" | "backups" | "settings" | "access";
type BatteryTelemetry = { available: boolean; percent: number | null; status: string };
type Overview = { container?: string; health?: string; onlinePlayers?: string[]; onlineCount?: number; maxPlayers?: number; javaHost?: string; javaPort?: number; bedrockHost?: string; bedrockPort?: number; bedrockTransport?: string; playersAvailable?: boolean; battery?: BatteryTelemetry };
type MinecraftSettings = { viewDistance: number; simulationDistance: number; maxPlayers: number; whitelistEnabled: boolean; type: string; version: string; memory: string; motd: string; whitelistedPlayers: string[]; ops: string[]; playerNamesRedacted?: boolean };
type PlayerData = { online: string[]; whitelisted: string[]; operators: string[]; available: boolean };
type Plugin = { name: string; size: number; modified: number };
type UpdateStatus = { configured: boolean; running: boolean; result?: string; exitCode?: string; startMonotonic?: string };

const tabs: { id: Tab; label: string; icon: typeof Activity }[] = [
  { id: "overview", label: "Overview", icon: Activity }, { id: "players", label: "Players", icon: Users },
  { id: "plugins", label: "Plugins", icon: ListPlus }, { id: "console", label: "Console", icon: TerminalSquare },
  { id: "logs", label: "Logs", icon: FileClock }, { id: "backups", label: "Backups", icon: HardDrive },
  { id: "settings", label: "Settings", icon: Settings2 }, { id: "access", label: "Account & access", icon: Shield },
];
const defaultSettings: MinecraftSettings = { viewDistance: 6, simulationDistance: 4, maxPlayers: 10, whitelistEnabled: false, type: "PAPER", version: "LATEST", memory: "2G", motd: "TMP Server", whitelistedPlayers: [], ops: [], playerNamesRedacted: false };

function prettyBytes(bytes: number) {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  const index = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  return `${(bytes / 1024 ** index).toFixed(index ? 1 : 0)} ${units[index]}`;
}
function MinecraftState({ value }: { value?: string }) {
  const state = (value || "unknown").toLowerCase();
  return <span className={`mc-state ${state === "running" || state === "healthy" ? "good" : state === "starting" || state === "restarting" ? "pending" : "bad"}`}><i />{state}</span>;
}
function BatteryBadge({ value }: { value?: BatteryTelemetry }) {
  const percentValue = value?.available === true && typeof value.percent === "number" ? value.percent : null;
  const percent = percentValue === null ? "N/A" : `${percentValue}%`;
  const title = percentValue === null ? "Laptop battery not detected by host" : `Laptop battery: ${percentValue}% · ${value?.status ?? "status unavailable"}`;
  return <span className={`tmp-mc-battery ${percentValue !== null && percentValue <= 20 ? "low" : ""}`} title={title} aria-label={title}><Battery size={14} /><b>{percent}</b></span>;
}

export default function TMPMinecraft() {
  const { user, request, signOut } = useTMPAuth();
  const [tab, setTab] = useState<Tab>("overview");
  const [theme, setTheme] = useState<"light" | "dark">(() => { try { return localStorage.getItem("tmp-minecraft-theme") === "light" ? "light" : "dark"; } catch { return "dark"; } });
  const [overview, setOverview] = useState<Overview | null>(null);
  const [settings, setSettings] = useState<MinecraftSettings>(defaultSettings);
  const [players, setPlayers] = useState<PlayerData>({ online: [], whitelisted: [], operators: [], available: false });
  const [plugins, setPlugins] = useState<Plugin[]>([]);
  const [logs, setLogs] = useState<string[]>([]);
  const [consoleLines, setConsoleLines] = useState<string[]>([]);
  const [command, setCommand] = useState("");
  const [playerName, setPlayerName] = useState("");
  const [reason, setReason] = useState("");
  const [pluginBusy, setPluginBusy] = useState(false);
  const [busy, setBusy] = useState(false);
  const [updating, setUpdating] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [lastUpdated, setLastUpdated] = useState("");
  const readOnly = user?.role === "viewer";

  useEffect(() => { document.title = "TMP Minecraft Operations · TMP Server"; }, []);
  useEffect(() => { try { localStorage.setItem("tmp-minecraft-theme", theme); } catch { /* Local preference only. */ } }, [theme]);

  const getJson = useCallback(async <T,>(path: string): Promise<T> => {
    const response = await request(path);
    const payload = await response.json().catch(() => ({})) as T & { error?: string };
    if (!response.ok) throw new Error(payload.error || `Request failed (HTTP ${response.status}).`);
    return payload;
  }, [request]);

  const loadOverview = useCallback(async () => {
    if (!user) return;
    const [overviewPayload, settingsPayload] = await Promise.all([
      getJson<Overview>("/api/minecraft/overview"), getJson<{ settings: MinecraftSettings }>("/api/minecraft/settings"),
    ]);
    let playersPayload: PlayerData | null = null;
    let pluginsPayload: { plugins: Plugin[] } | null = null;
    if (user.role !== "viewer") {
      [playersPayload, pluginsPayload] = await Promise.all([
        getJson<PlayerData>("/api/minecraft/players"), getJson<{ plugins: Plugin[] }>("/api/minecraft/plugins"),
      ]);
    }
    setOverview(overviewPayload);
    setSettings({ ...defaultSettings, ...settingsPayload.settings });
    setPlayers(playersPayload ? { ...playersPayload, online: playersPayload.online || [], whitelisted: playersPayload.whitelisted || [], operators: playersPayload.operators || [], available: playersPayload.available ?? false } : { online: [], whitelisted: [], operators: [], available: overviewPayload.playersAvailable ?? false });
    setPlugins(Array.isArray(pluginsPayload?.plugins) ? pluginsPayload.plugins : []);
    setLastUpdated(new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }));
    setError("");
  }, [getJson, user]);

  const loadLogs = useCallback(async () => {
    const payload = await getJson<{ lines?: string[] }>("/api/minecraft/logs");
    setLogs(Array.isArray(payload.lines) ? payload.lines : []);
  }, [getJson]);

  const refresh = useCallback(async () => {
    setBusy(true); setError("");
    try { await loadOverview(); if (tab === "logs") await loadLogs(); }
    catch (failure) { setError(failure instanceof Error ? failure.message : "Minecraft status could not be loaded."); }
    finally { setBusy(false); }
  }, [loadOverview, loadLogs, tab]);

  useEffect(() => { void refresh(); }, [refresh]);
  useEffect(() => { const timer = window.setInterval(() => { void loadOverview().catch(failure => setError(failure instanceof Error ? failure.message : "Minecraft status refresh failed.")); }, 15000); return () => window.clearInterval(timer); }, [loadOverview]);
  useEffect(() => { if (tab === "logs") void loadLogs().catch(failure => setError(failure instanceof Error ? failure.message : "Minecraft logs are unavailable.")); }, [tab, loadLogs]);

  async function post(path: string, body: Record<string, unknown>) {
    const response = await request(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const payload = await response.json().catch(() => ({})) as { error?: string; output?: string; previousStartMonotonic?: string };
    if (!response.ok) throw new Error(payload.error || `Request failed (HTTP ${response.status}).`);
    return payload;
  }

  async function runAction(label: string, path: string, body: Record<string, unknown>, confirmText?: string) {
    if (readOnly) return;
    if (confirmText && !window.confirm(confirmText)) return;
    setBusy(true); setError(""); setMessage("");
    try { const result = await post(path, body); setMessage(result.output || `${label} completed.`); await loadOverview(); }
    catch (failure) { setError(failure instanceof Error ? failure.message : `${label} failed.`); }
    finally { setBusy(false); }
  }

  async function updateMinecraft() {
    if (readOnly || busy || !window.confirm("Update Minecraft now? The server will be backed up to the verified external HDD first. Players online will cause the update to stop safely; Paper, Geyser, and Floodgate updates are included.")) return;
    setBusy(true); setUpdating(true); setError(""); setMessage("");
    try {
      const queued = await post("/api/minecraft/lifecycle", { action: "update" });
      const previousStart = queued.previousStartMonotonic || "0";
      setMessage(queued.output || "Minecraft update queued. Waiting for the safe updater…");
      const deadline = Date.now() + 15 * 60 * 1000;
      while (Date.now() < deadline) {
        await new Promise(resolve => window.setTimeout(resolve, 3500));
        const status = await getJson<UpdateStatus>("/api/minecraft/update-status");
        if (!status.configured) throw new Error("The host has no manual-update service installed yet.");
        if (status.running) {
          setMessage("Minecraft update is running: creating the HDD backup, applying updates, then checking server health. This can take several minutes.");
          continue;
        }
        if (status.startMonotonic && status.startMonotonic !== previousStart) {
          if (status.result === "success" && status.exitCode === "0") {
            setMessage("Minecraft update finished successfully. Refreshing live server status…");
            await loadOverview();
            setMessage("Minecraft update completed and the server is healthy.");
            return;
          }
          if (status.result && status.result !== "success") {
            throw new Error(status.exitCode === "75" ? "Update was safely deferred because players are online or another update/backup is in progress. Retry when the server is empty." : `Minecraft update did not complete successfully (systemd result: ${status.result}, exit ${status.exitCode || "unknown"}). Check the host journal: sudo journalctl -u tmpserver-minecraft-update-manual.service -n 80 --no-pager`);
          }
        }
      }
      throw new Error("The update is still running or its status could not be confirmed. Refresh the page and check the host journal before retrying.");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Minecraft update failed.");
    } finally {
      setBusy(false); setUpdating(false);
    }
  }

  async function saveSettings(event: FormEvent) {
    event.preventDefault(); if (readOnly) return;
    await runAction("Minecraft settings saved", "/api/minecraft/settings", {
      viewDistance: Number(settings.viewDistance), simulationDistance: Number(settings.simulationDistance), maxPlayers: Number(settings.maxPlayers),
      whitelistEnabled: settings.whitelistEnabled, type: settings.type, version: settings.version, memory: settings.memory,
      motd: settings.motd, whitelistedPlayers: settings.whitelistedPlayers, ops: settings.ops,
    }, "Apply these server settings? A verified external-HDD backup is made before the server is restarted.");
  }

  async function sendCommand(event: FormEvent) {
    event.preventDefault(); const value = command.trim(); if (!value || readOnly) return;
    setBusy(true); setError(""); setMessage("");
    try { const result = await post("/api/minecraft/command", { command: value }); setConsoleLines(lines => [...lines, `> ${value}`, result.output || "Command accepted."].slice(-100)); setCommand(""); }
    catch (failure) { setError(failure instanceof Error ? failure.message : "Command failed."); }
    finally { setBusy(false); }
  }

  async function playerOperation(action: "op" | "deop" | "kick" | "ban" | "pardon" | "add" | "remove", name = playerName.trim()) {
    if (!/^[A-Za-z0-9_.]{3,16}$/.test(name)) { setError("Use a valid Java username (3–16 letters, numbers, underscore, or dot)."); return; }
    const endpoint = action === "add" || action === "remove" ? "/api/minecraft/whitelist" : "/api/minecraft/players";
    const payload = action === "add" || action === "remove" ? { username: name, action } : { username: name, action, reason: reason.trim() };
    await runAction(`${action} ${name}`, endpoint, payload, `${action.toUpperCase()} ${name}?`);
    setPlayerName(""); setReason("");
  }

  async function uploadPlugins(event: React.ChangeEvent<HTMLInputElement>) {
    const selected = Array.from(event.target.files || []); event.target.value = "";
    if (!selected.length || readOnly) return;
    setPluginBusy(true); setError(""); setMessage("");
    const failures: string[] = [];
    for (const file of selected) {
      if (!file.name.toLowerCase().endsWith(".jar") || file.size > 50 * 1024 * 1024) { failures.push(`${file.name}: choose a .jar up to 50 MiB`); continue; }
      try {
        const response = await request(`/api/minecraft/plugins/upload?filename=${encodeURIComponent(file.name)}`, { method: "POST", headers: { "Content-Type": "application/java-archive" }, body: file });
        const payload = await response.json().catch(() => ({})) as { error?: string };
        if (!response.ok) throw new Error(payload.error || `HTTP ${response.status}`);
      } catch (failure) { failures.push(`${file.name}: ${failure instanceof Error ? failure.message : "upload failed"}`); }
    }
    try { const result = await getJson<{ plugins?: Plugin[] }>("/api/minecraft/plugins"); setPlugins(result.plugins || []); }
    catch (failure) { failures.push(failure instanceof Error ? failure.message : "Could not refresh plugin inventory."); }
    setMessage(failures.length ? "Plugin upload batch finished; review the reported errors." : `${selected.length} plugin file${selected.length === 1 ? "" : "s"} uploaded. Restart Minecraft to load them.`);
    if (failures.length) setError(failures.join(" · "));
    setPluginBusy(false);
  }

  async function deletePlugin(plugin: Plugin) {
    if (readOnly || !window.confirm(`Delete ${plugin.name}? Its configuration folder will be left untouched.`)) return;
    setPluginBusy(true); setError("");
    try { await post("/api/minecraft/plugins/delete", { name: plugin.name }); setPlugins(items => items.filter(item => item.name !== plugin.name)); setMessage(`${plugin.name} removed. Restart Minecraft to apply.`); }
    catch (failure) { setError(failure instanceof Error ? failure.message : "Plugin deletion failed."); }
    finally { setPluginBusy(false); }
  }

  const filteredPlugins = useMemo(() => plugins.filter(plugin => plugin.name.toLowerCase().includes(query.toLowerCase())), [plugins, query]);
  const playerRows = useMemo(() => Array.from(new Set([...players.online, ...players.whitelisted, ...players.operators])).filter(name => name.toLowerCase().includes(query.toLowerCase())).sort((a,b) => a.localeCompare(b)), [players, query]);
  if (!user) return null;

  return <div className="tmp-mc-app" data-theme={theme}>
    <aside className="tmp-mc-sidebar"><a className="tmp-mc-brand" href="https://minecraft.tmpserver.com/"><span className="tmp-mc-brand-mark"><span className="tmp-mc-cube">T</span></span><span><strong>TMP</strong><b>MINECRAFT OPS</b><small>SERVER CONTROL PLANE</small></span></a>
      <div className="tmp-mc-server-card"><span className="tmp-mc-server-avatar">MC</span><span><strong>Survival server</strong><small>play.tmpserver.com</small></span><MinecraftState value={overview?.health} /></div>
      <nav className="tmp-mc-nav" aria-label="Minecraft operations">{tabs.filter(item => !readOnly || ["overview", "logs", "settings", "access"].includes(item.id)).map(item => <button key={item.id} className={tab === item.id ? "active" : ""} onClick={() => setTab(item.id)}><item.icon size={17} /><span>{item.label}</span>{item.id === "access" && user.role === "owner" && <i className="tmp-mc-nav-owner">Owner</i>}</button>)}</nav>
      <div className="tmp-mc-sidebar-bottom"><div className="tmp-mc-account"><span className="tmp-mc-user-avatar">{user.email.slice(0,1).toUpperCase()}</span><span><strong>{user.email.split("@")[0]}</strong><small>{user.role} · Minecraft access</small></span></div><button className="tmp-mc-side-action" onClick={() => void signOut()}><LogOut size={15} /> Sign out</button><p>Viewer: read-only · Admin: Minecraft controls</p></div>
    </aside>
    <main className="tmp-mc-main"><header className="tmp-mc-topbar"><div className="tmp-mc-breadcrumb"><span>Workspace</span><ChevronRight size={14} /><strong>Minecraft</strong><ChevronRight size={14} /><b>{tabs.find(item => item.id === tab)?.label}</b></div><div className="tmp-mc-top-actions"><BatteryBadge value={overview?.battery} /><span className="tmp-mc-session-chip"><ShieldCheck size={14} /> {user.role.toUpperCase()}</span><button className="tmp-mc-icon-button" title="Toggle light/dark mode" aria-label="Toggle light and dark mode" onClick={() => setTheme(theme === "dark" ? "light" : "dark")}>{theme === "dark" ? <Sun size={17} /> : <Moon size={17} />}</button><button className="tmp-mc-button secondary" onClick={() => void refresh()} disabled={busy}><RefreshCw size={15} className={busy ? "mc-spin" : ""} /> Refresh</button><a className="tmp-mc-icon-button" href="mailto:infrastructure@tmp-inc.uk" aria-label="Contact support"><CircleHelp size={17} /></a></div></header>
      <div className="tmp-mc-content"><div className="tmp-mc-page-title"><div><p className="tmp-mc-eyebrow">TMP SERVER / MINECRAFT OPERATIONS</p><h1>{tab === "overview" ? "Server overview" : tabs.find(item => item.id === tab)?.label}</h1><p>{tab === "overview" ? "Monitor health, players, and live server operations." : "Manage your Minecraft server from one role-aware control panel."}</p></div><span className="tmp-mc-updated">{lastUpdated ? `Updated ${lastUpdated}` : "Connecting to host agent…"}</span></div>
        {readOnly && <div className="tmp-mc-viewer-banner"><LockKeyhole size={16} /><span><strong>Viewer access</strong> — you can inspect status, non-identifying settings, and bounded logs with player names redacted; player inventories and plugin listings are Admin-only.</span></div>}
        {error && <div className="tmp-mc-alert error" role="alert"><X size={16} /><span>{error}</span><button onClick={() => setError("")}>Dismiss</button></div>}{message && <div className="tmp-mc-alert success" role="status"><Check size={16} /><span>{message}</span><button onClick={() => setMessage("")}>Dismiss</button></div>}
        {tab === "overview" && <>
          <section className="tmp-mc-hero"><div><span className="tmp-mc-eyebrow">LIVE SERVER STATUS</span><h2>play.tmpserver.com</h2><p>Java and Bedrock clients connect through this public address.</p></div><MinecraftState value={overview?.health} /><div className="tmp-mc-hero-actions">{(["start","restart","update","stop"] as const).map(action => <button key={action} className={`tmp-mc-button ${action === "stop" ? "danger" : action === "start" ? "primary" : "secondary"}`} disabled={readOnly || busy} onClick={() => action === "update" ? void updateMinecraft() : void runAction(`Minecraft ${action}`, "/api/minecraft/lifecycle", { action }, `${action.toUpperCase()} the live Minecraft server? The host will create a verified external-HDD backup first when required.`)}>{action === "start" ? <Play size={14} /> : action === "stop" ? <Ban size={14} /> : action === "update" ? (updating ? <LoaderCircle size={14} className="mc-spin" /> : <CloudDownload size={14} />) : <RefreshCw size={14} />}{action === "update" && updating ? "updating…" : action}</button>)}</div></section>
          <section className="tmp-mc-stat-grid"><article><span>PLAYERS ONLINE</span><strong>{overview?.onlineCount ?? "—"}<small> / {overview?.maxPlayers ?? settings.maxPlayers}</small></strong><p>{overview?.playersAvailable ? "Live RCON status" : "Player query unavailable"}</p><Users size={18} /></article><article><span>PLUGINS</span><strong>{readOnly ? "Admin-only" : plugins.length}</strong><p>{readOnly ? "Plugin inventory hidden" : "Installed JAR files"}</p><ListPlus size={18} /></article><article><span>JAVA EDITION</span><strong>{overview?.javaPort ?? 25565}</strong><p>{overview?.javaHost || "play.tmpserver.com"} · TCP</p><TerminalSquare size={18} /></article><article><span>BEDROCK EDITION</span><strong>{overview?.bedrockPort ?? 19132}</strong><p>{overview?.bedrockHost || "play.tmpserver.com"} · TCP + UDP</p><Users size={18} /></article></section>
          <section className="tmp-mc-two-col"><article className="tmp-mc-panel"><header><div><span className="tmp-mc-eyebrow">SERVER CONFIGURATION</span><h2>Runtime profile</h2></div><button className="tmp-mc-text-button" onClick={() => setTab("settings")}>Edit settings <ChevronRight size={14} /></button></header><div className="tmp-mc-runtime-list"><div><span>Server software</span><b>{settings.type} {settings.version}</b></div><div><span>Memory allocation</span><b>{settings.memory}</b></div><div><span>View / simulation distance</span><b>{settings.viewDistance} / {settings.simulationDistance} chunks</b></div><div><span>Whitelist</span><b>{settings.whitelistEnabled ? "Enabled" : "Disabled"}</b></div><div><span>Players</span><b>{settings.playerNamesRedacted ? "Names hidden for Viewer" : `${settings.whitelistedPlayers.length} whitelisted · ${settings.ops.length} operators`}</b></div></div></article><article className="tmp-mc-panel"><header><div><span className="tmp-mc-eyebrow">CONNECTED PLAYERS</span><h2>Online now</h2></div>{!readOnly && <button className="tmp-mc-text-button" onClick={() => setTab("players")}>Manage players <ChevronRight size={14} /></button>}</header><div className="tmp-mc-online-list">{readOnly ? <p>{overview?.onlineCount ?? 0} player(s) online · names hidden for Viewer.</p> : players.online.length ? players.online.map(player => <div key={player}><span className="tmp-mc-player-avatar">{player.slice(0,1).toUpperCase()}</span><b>{player}</b>{players.operators.includes(player) && <span className="tmp-mc-role-tag">OP</span>}</div>) : <p>{players.available ? "No players are online right now." : "Live player data is unavailable while Minecraft is stopped."}</p>}</div></article></section>
        </>}
        {tab === "players" && !readOnly && <section className="tmp-mc-panel"><header><div><span className="tmp-mc-eyebrow">PLAYER MANAGEMENT</span><h2>Players, whitelist & operators</h2></div><div className="tmp-mc-toolbar"><label><Search size={15} /><input value={query} onChange={event => setQuery(event.target.value)} placeholder="Search players" /></label><button className="tmp-mc-button secondary" onClick={() => void refresh()}><RefreshCw size={14} /> Refresh list</button></div></header><div className="tmp-mc-player-add"><label>Java username<input value={playerName} onChange={event => setPlayerName(event.target.value)} placeholder="PlayerName" maxLength={16} /></label><label>Reason <input value={reason} onChange={event => setReason(event.target.value)} placeholder="Optional reason for kick or ban" maxLength={120} /></label><button className="tmp-mc-button secondary" disabled={readOnly || busy} onClick={() => void playerOperation("add")}><ShieldCheck size={14} /> Whitelist</button><button className="tmp-mc-button secondary" disabled={readOnly || busy} onClick={() => void playerOperation("op")}><Shield size={14} /> Make operator</button></div><div className="tmp-mc-table-scroll"><table className="tmp-mc-table"><thead><tr><th>PLAYER</th><th>STATUS</th><th>WHITELIST</th><th>OPERATOR</th><th>ACTIONS</th></tr></thead><tbody>{playerRows.map(name => <tr key={name}><td><span className="tmp-mc-player-cell"><span className="tmp-mc-player-avatar">{name.slice(0,1).toUpperCase()}</span><b>{name}</b></span></td><td>{players.online.includes(name) ? <MinecraftState value="online" /> : <span className="tmp-mc-muted">Offline</span>}</td><td>{players.whitelisted.includes(name) ? <span className="tmp-mc-yes"><Check size={13} /> Listed</span> : <span className="tmp-mc-muted">No</span>}</td><td>{players.operators.includes(name) ? <span className="tmp-mc-role-tag">OP</span> : <span className="tmp-mc-muted">—</span>}</td><td><div className="tmp-mc-row-actions"><button disabled={readOnly || busy} onClick={() => void playerOperation(players.operators.includes(name) ? "deop" : "op", name)}>{players.operators.includes(name) ? "Deop" : "Op"}</button><button disabled={readOnly || busy} onClick={() => void playerOperation(players.whitelisted.includes(name) ? "remove" : "add", name)}>{players.whitelisted.includes(name) ? "Unwhitelist" : "Whitelist"}</button><button className="danger-text" disabled={readOnly || busy || !players.online.includes(name)} onClick={() => void playerOperation("kick", name)}>Kick</button><button className="danger-text" disabled={readOnly || busy} onClick={() => void playerOperation("ban", name)}>Ban</button><button disabled={readOnly || busy} onClick={() => void playerOperation("pardon", name)}>Pardon</button></div></td></tr>)}{!playerRows.length && <tr><td colSpan={5} className="tmp-mc-empty">No player records found. Add a username above to manage whitelist or operator access.</td></tr>}</tbody></table></div><p className="tmp-mc-footnote">Player moderation actions run via authenticated RCON. Whitelist changes follow the Minecraft server's current whitelist configuration.</p></section>}
        {tab === "plugins" && !readOnly && <section className="tmp-mc-panel"><header><div><span className="tmp-mc-eyebrow">PAPER PLUGINS</span><h2>Plugin inventory <small>{plugins.length}</small></h2></div><div className="tmp-mc-toolbar"><label><Search size={15} /><input value={query} onChange={event => setQuery(event.target.value)} placeholder="Filter plugins" /></label><label className={`tmp-mc-button primary mc-upload-button ${readOnly || pluginBusy ? "disabled" : ""}`}><Upload size={14} /> {pluginBusy ? "Uploading…" : "Upload .jar files"}<input type="file" accept=".jar,application/java-archive" multiple disabled={readOnly || pluginBusy} onChange={event => void uploadPlugins(event)} /></label></div></header><div className="tmp-mc-plugin-grid">{filteredPlugins.map(plugin => <article key={plugin.name} className="tmp-mc-plugin-card"><span className="tmp-mc-plugin-icon"><ListPlus size={19} /></span><div className="tmp-mc-plugin-info"><b>{plugin.name}</b><small>{prettyBytes(plugin.size)} · updated {new Date(plugin.modified * 1000).toLocaleDateString()}</small><span>Installed JAR · restart required to activate changes</span></div><button className="tmp-mc-icon-button danger-icon" disabled={readOnly || pluginBusy} title={`Delete ${plugin.name}`} onClick={() => void deletePlugin(plugin)}><Trash2 size={16} /></button></article>)}{!filteredPlugins.length && <div className="tmp-mc-empty-state"><ListPlus size={25} /><b>{plugins.length ? "No matching plugins" : "No plugins found"}</b><span>Upload a valid Paper/Bukkit plugin JAR. The host checks the archive manifest before saving.</span></div>}</div><p className="tmp-mc-footnote">Plugin files are restricted to valid plugin JARs up to 50 MiB. Uploading or removing a plugin does not silently restart the server.</p></section>}
        {tab === "console" && !readOnly && <section className="tmp-mc-panel"><header><div><span className="tmp-mc-eyebrow">REMOTE CONSOLE</span><h2>Minecraft commands</h2></div><span className="tmp-mc-console-secure"><LockKeyhole size={13} /> Role-protected RCON</span></header><div className="tmp-mc-console-output" aria-live="polite">{consoleLines.length ? consoleLines.map((line,index) => <pre key={`${index}-${line}`}>{line}</pre>) : <p>Console commands and responses appear here during this session.</p>}</div><form className="tmp-mc-console-form" onSubmit={sendCommand}><span>/</span><input value={command} onChange={event => setCommand(event.target.value)} placeholder={readOnly ? "Viewer access is read-only" : "say Server maintenance in 10 minutes"} disabled={readOnly || busy} maxLength={240} /><button className="tmp-mc-button primary" disabled={readOnly || busy || !command.trim()}><TerminalSquare size={14} /> Run command</button></form><p className="tmp-mc-footnote">One command per request, maximum 240 characters. Never paste secrets or shell commands here; this console sends Minecraft commands only.</p></section>}
        {tab === "logs" && <section className="tmp-mc-panel"><header><div><span className="tmp-mc-eyebrow">RECENT OUTPUT</span><h2>Server logs</h2></div><button className="tmp-mc-button secondary" onClick={() => void loadLogs().catch(failure => setError(failure instanceof Error ? failure.message : "Logs unavailable."))}><RefreshCw size={14} /> Refresh logs</button></header><div className="tmp-mc-log-view">{logs.length ? logs.map((line,index) => <pre key={`${index}-${line}`}><span>{String(index + 1).padStart(3,"0")}</span>{line}</pre>) : <p>No logs returned. The server may be stopped or the host agent may be unreachable.</p>}</div><p className="tmp-mc-footnote">Bounded to the most recent 200 lines by the host agent.</p></section>}
        {tab === "backups" && !readOnly && <section className="tmp-mc-panel"><header><div><span className="tmp-mc-eyebrow">SERVER RECOVERY</span><h2>Verified Minecraft backup</h2></div><HardDrive size={20} /></header><div className="tmp-mc-backup-card"><span className="tmp-mc-backup-icon"><HardDrive size={22} /></span><div><h3>External HDD backup destination</h3><p>The host agent requires a verified mounted external drive. It refuses to silently fall back to the system disk.</p><code>/opt/tmpserver/cloud/minecraft-latest.tar.gz</code></div></div><div className="tmp-mc-backup-info"><div><span>Last reported snapshot</span><b>Created on demand</b></div><div><span>Safety behavior</span><b>Save-all flush before archive</b></div><div><span>Lifecycle protection</span><b>Backup before stop, restart, update, or settings apply</b></div></div><button className="tmp-mc-button primary" disabled={readOnly || busy} onClick={() => void runAction("Minecraft backup", "/api/minecraft/backup", {}, "Create/replace the rolling Minecraft backup on the verified external HDD?")}><ArrowDownToLine size={15} /> Create backup now</button><p className="tmp-mc-footnote">This control creates the current rolling backup only; it does not create a full-system image or replace the separate 10 PM system backup task.</p></section>}
        {tab === "settings" && <section className="tmp-mc-panel"><header><div><span className="tmp-mc-eyebrow">SERVER CONFIGURATION</span><h2>Minecraft settings</h2></div><span className="tmp-mc-config-note">Changes trigger a protected restart</span></header>{readOnly && <div className="tmp-mc-viewer-banner"><LockKeyhole size={15} /> Viewer role cannot edit settings.</div>}<form className="tmp-mc-settings-form" onSubmit={saveSettings}><label>Server software<select disabled={readOnly} value={settings.type} onChange={event => setSettings(value => ({ ...value, type: event.target.value }))}><option>PAPER</option><option>PURPUR</option><option>SPIGOT</option><option>VANILLA</option><option>FABRIC</option><option>FORGE</option><option>NEOFORGE</option></select></label><label>Minecraft version<input disabled={readOnly} value={settings.version} onChange={event => setSettings(value => ({ ...value, version: event.target.value }))} placeholder="LATEST" maxLength={32} /></label><label>Memory allocation<input disabled={readOnly} value={settings.memory} onChange={event => setSettings(value => ({ ...value, memory: event.target.value }))} placeholder="2G" maxLength={5} /></label><label>Maximum players<input type="number" min={1} max={1000} disabled={readOnly} value={settings.maxPlayers} onChange={event => setSettings(value => ({ ...value, maxPlayers: Number(event.target.value) }))} /></label><label>View distance<input type="number" min={2} max={32} disabled={readOnly} value={settings.viewDistance} onChange={event => setSettings(value => ({ ...value, viewDistance: Number(event.target.value) }))} /></label><label>Simulation distance<input type="number" min={2} max={32} disabled={readOnly} value={settings.simulationDistance} onChange={event => setSettings(value => ({ ...value, simulationDistance: Number(event.target.value) }))} /></label><label className="mc-setting-wide">Message of the day<input disabled={readOnly} value={settings.motd} onChange={event => setSettings(value => ({ ...value, motd: event.target.value }))} maxLength={160} /></label><label className="mc-setting-toggle"><input type="checkbox" disabled={readOnly} checked={settings.whitelistEnabled} onChange={event => setSettings(value => ({ ...value, whitelistEnabled: event.target.checked }))} /><span><b>Enable whitelist</b><small>Restrict access to configured Minecraft usernames.</small></span></label><label className="mc-setting-wide">Whitelisted usernames <span>{settings.playerNamesRedacted ? "Hidden for Viewer" : "comma separated · up to 100"}</span><textarea disabled={readOnly} value={settings.whitelistedPlayers.join(", ")} onChange={event => setSettings(value => ({ ...value, whitelistedPlayers: event.target.value.split(",").map(item => item.trim()).filter(Boolean) }))} rows={3} /></label><label className="mc-setting-wide">Operator usernames <span>{settings.playerNamesRedacted ? "Hidden for Viewer" : "comma separated · up to 100"}</span><textarea disabled={readOnly} value={settings.ops.join(", ")} onChange={event => setSettings(value => ({ ...value, ops: event.target.value.split(",").map(item => item.trim()).filter(Boolean) }))} rows={3} /></label><div className="mc-settings-footer"><span>Host input validation is enforced independently of this form.</span><button className="tmp-mc-button primary" type="submit" disabled={readOnly || busy}><Save size={15} /> Save settings safely</button></div></form></section>}
        {tab === "access" && <>{user?.role === "owner" && <TMPAccountSecurity embedded />}<section className="tmp-mc-panel mc-access-note"><header><div><span className="tmp-mc-eyebrow">ACCESS MODEL</span><h2>Minecraft access</h2></div><UserRoundCog size={20} /></header><p>One password-protected sign-in is shared across TMP sites. The owner has access across TMP Server, Mail, Cloud, and Minecraft; collaborators are restricted to this Minecraft panel. Account security and invitation management remain owner-only.</p><div className="tmp-mc-access-grid"><div><b>Viewer</b><span>Read-only Minecraft overview, non-identifying settings, and bounded logs with player names redacted. Player and plugin inventories are hidden.</span></div><div><b>Admin</b><span>Can use approved Minecraft controls, player tools, and plugin management. No access to the TMP dashboard, Mail, Cloud, account security, OAuth, or host OS/shell.</span></div><div><b>Owner</b><span>Retains full access across TMP sites and controls collaborator invitations and roles.</span></div></div></section></>}
      </div>
      <footer className="tmp-mc-footer"><span><span className="tmp-mc-footer-mark">TMP</span> Minecraft Operations</span><span>Java {overview?.javaHost || "play.tmpserver.com"}:{overview?.javaPort || 25565} · Bedrock TCP + UDP {overview?.bedrockPort || 19132}</span></footer>
    </main>
  </div>;
}
