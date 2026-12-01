import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { SECRET_MASK, splitKeywords, timeAgo } from "../lib";
import { currentSubscription, disablePush, enablePush, pushNeedsHttps, pushSupported } from "../push";
import type { AlertRule, Category } from "../types";

export default function AlertsPage() {
  return (
    <div>
      <div className="toolbar">
        <div>
          <p className="eyebrow">Don't miss what matters</p>
          <h1 className="page-title">Alerts</h1>
        </div>
      </div>
      <Inbox />
      <Rules />
      <PeopleAlerts />
      <Channels />
    </div>
  );
}

function Inbox() {
  const qc = useQueryClient();
  const inbox = useQuery({ queryKey: ["notifications"], queryFn: () => api.notifications(50), refetchInterval: 60_000 });
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["notifications"] });
    qc.invalidateQueries({ queryKey: ["alerts-unread"] });
  };
  const readAll = useMutation({ mutationFn: api.readAllAlerts, onSuccess: refresh });
  const readOne = useMutation({ mutationFn: api.readAlert, onSuccess: refresh });

  const list = inbox.data?.notifications ?? [];
  return (
    <section className="person-section">
      <div className="section-head">
        <h2>Inbox</h2>
        {(inbox.data?.unread_count ?? 0) > 0 && (
          <button className="btn ghost small" onClick={() => readAll.mutate()} disabled={readAll.isPending}>
            Mark all read
          </button>
        )}
      </div>
      {inbox.isPending && <p className="muted">Loading…</p>}
      {inbox.isSuccess && list.length === 0 && (
        <p className="muted">No alerts yet. Add a keyword rule below, or turn on alerts for someone you follow.</p>
      )}
      <ul className="list alert-list">
        {list.map((n) => (
          <li key={n.id} className={"list-row alert-row" + (n.is_read ? " is-read" : "")}>
            {!n.is_read && <span className="unread-dot" aria-label="Unread" />}
            <div className="source-info">
              <div className="small">
                <span className="chip">{n.reason}</span> <span className="muted">{timeAgo(n.created_at)}</span>
                {n.channels.length > 0 && <span className="muted"> · sent to {n.channels.join(", ")}</span>}
              </div>
              <a
                href={n.item.url}
                target="_blank"
                rel="noopener noreferrer"
                className="alert-title"
                onClick={() => !n.is_read && readOne.mutate(n.id)}
              >
                {n.item.title}
              </a>
              <div className="muted small">
                {n.item.source.name}
                {n.item.source.paywalled && " 🔒"}
              </div>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

const SCORE_OPTIONS: { value: string; label: string }[] = [
  { value: "", label: "Any article" },
  { value: "1", label: "Top picks only (score ≥ 1)" },
  { value: "2", label: "Strong picks only (score ≥ 2)" },
];

function Rules() {
  const qc = useQueryClient();
  const rules = useQuery({ queryKey: ["alert-rules"], queryFn: api.alertRules });
  const categories = useQuery({ queryKey: ["categories"], queryFn: api.categories });
  const refresh = () => qc.invalidateQueries({ queryKey: ["alert-rules"] });
  const [name, setName] = useState("");
  const [keywords, setKeywords] = useState("");
  const [categoryId, setCategoryId] = useState("");
  const [minScore, setMinScore] = useState("");

  const create = useMutation({
    mutationFn: () =>
      api.createAlertRule({
        name: name.trim(),
        keywords: splitKeywords(keywords),
        category_id: categoryId ? Number(categoryId) : null,
        min_score: minScore ? Number(minScore) : null,
      }),
    onSuccess: () => {
      refresh();
      setName("");
      setKeywords("");
    },
  });
  const update = useMutation({
    mutationFn: ({ id, body }: { id: number; body: Record<string, unknown> }) => api.updateAlertRule(id, body),
    onSuccess: refresh,
  });
  const remove = useMutation({ mutationFn: api.deleteAlertRule, onSuccess: refresh });
  const catName = (id: number | null) => (categories.data ?? []).find((c: Category) => c.id === id)?.name;

  return (
    <section className="person-section">
      <div className="section-head">
        <h2>Keyword alerts</h2>
      </div>
      <p className="help">
        Get notified when a new article mentions these words. Spaces and hyphens are interchangeable. Only fresh
        articles alert: nothing older than 48 hours, and nothing from a source's first fetch.
      </p>
      <form
        className="add-interest"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim() && keywords.trim()) create.mutate();
        }}
      >
        <input className="input" placeholder="Name, e.g. Kafka releases" value={name} onChange={(e) => setName(e.target.value)} aria-label="Alert name" />
        <input
          className="input grow"
          placeholder="Keywords, comma-separated: Kafka 4, KRaft, zero-day"
          value={keywords}
          onChange={(e) => setKeywords(e.target.value)}
          aria-label="Keywords"
        />
        <select className="input" value={categoryId} onChange={(e) => setCategoryId(e.target.value)} aria-label="Only in category">
          <option value="">Any category</option>
          {(categories.data ?? []).map((c) => (
            <option key={c.id} value={c.id}>
              Only in {c.name}
            </option>
          ))}
        </select>
        <select className="input" value={minScore} onChange={(e) => setMinScore(e.target.value)} aria-label="Minimum score">
          {SCORE_OPTIONS.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
        <button className="btn primary" disabled={!name.trim() || !keywords.trim() || create.isPending}>
          Add alert
        </button>
      </form>
      {create.isError && <p className="error small">{create.error.message}</p>}
      <ul className="list">
        {(rules.data ?? []).map((rule: AlertRule) => (
          <li key={rule.id} className={"list-row" + (rule.enabled ? "" : " is-disabled")}>
            <div className="source-info">
              <strong>{rule.name}</strong>
              <div className="interest-keywords">
                {rule.keywords.map((k) => (
                  <span key={k} className="kw">
                    {k}
                  </span>
                ))}
              </div>
              <div className="muted small">
                {rule.category_id ? `Only in ${catName(rule.category_id) ?? "a deleted category"}` : "Any category"}
                {rule.min_score != null && ` · score ≥ ${rule.min_score}`}
              </div>
            </div>
            <div className="row-actions">
              <label className="check small">
                <input
                  type="checkbox"
                  checked={rule.enabled}
                  onChange={(e) => update.mutate({ id: rule.id, body: { enabled: e.target.checked } })}
                />
                On
              </label>
              <button className="btn danger small" onClick={() => window.confirm(`Delete "${rule.name}"?`) && remove.mutate(rule.id)}>
                Delete
              </button>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

function PeopleAlerts() {
  const people = useQuery({ queryKey: ["people"], queryFn: api.people });
  const on = (people.data ?? []).filter((p) => p.notify_level !== "off");
  return (
    <section className="person-section">
      <div className="section-head">
        <h2>People alerts</h2>
      </div>
      <p className="help">Turn these on per person, under “Alerts” on their profile.</p>
      {on.length === 0 ? (
        <p className="muted small">No one yet.</p>
      ) : (
        <div className="area-list-people">
          {on.map((p) => (
            <Link key={p.id} to={`/person/${p.id}`} className="person-chip">
              {p.name}
              <span className="muted small"> · {p.notify_level === "all" ? "everything" : "posts by them"}</span>
            </Link>
          ))}
        </div>
      )}
    </section>
  );
}

function Channels() {
  const qc = useQueryClient();
  const settings = useQuery({ queryKey: ["channel-settings"], queryFn: api.channelSettings });
  const [webhook, setWebhook] = useState("");
  const [deviceOn, setDeviceOn] = useState<boolean | null>(null);
  const [pushError, setPushError] = useState<string | null>(null);

  useEffect(() => {
    if (settings.data) setWebhook(settings.data.discord_webhook);
  }, [settings.data]);
  useEffect(() => {
    currentSubscription().then((s) => setDeviceOn(!!s));
  }, []);

  const save = useMutation({
    mutationFn: () => api.saveChannelSettings({ discord_webhook: webhook.trim() || null }),
    onSuccess: (data) => qc.setQueryData(["channel-settings"], data),
  });
  const test = useMutation({ mutationFn: api.testAlert });
  const togglePush = useMutation({
    mutationFn: async () => {
      setPushError(null);
      if (deviceOn) await disablePush();
      else await enablePush(settings.data!.push_public_key);
    },
    onSuccess: () => {
      setDeviceOn(!deviceOn);
      qc.invalidateQueries({ queryKey: ["channel-settings"] });
    },
    onError: (e: Error) => setPushError(e.message),
  });

  return (
    <section className="person-section">
      <div className="section-head">
        <h2>Where alerts go</h2>
      </div>
      <div className="channels">
        <div className="channel">
          <strong>🔔 In the app</strong>
          <p className="muted small">Always on. The bell in the top bar shows unread alerts.</p>
        </div>

        <div className="channel">
          <strong>📱 Push notifications</strong>
          <p className="muted small">
            On this device: {deviceOn ? "on" : "off"} · {settings.data?.push_devices ?? 0} device(s) in total.
            {pushNeedsHttps() && " Needs HTTPS, so open the app through your Cloudflare address."}
            {" On iPhone, add the app to your Home Screen first (Share → Add to Home Screen)."}
          </p>
          <button
            className={"btn small" + (deviceOn ? "" : " primary")}
            disabled={!pushSupported() || !settings.data || togglePush.isPending || deviceOn === null}
            onClick={() => togglePush.mutate()}
          >
            {deviceOn ? "Turn off on this device" : "Turn on for this device"}
          </button>
          {!pushSupported() && <p className="muted small">This browser doesn't support push notifications.</p>}
          {pushError && <p className="error small">{pushError}</p>}
        </div>

        <div className="channel">
          <strong>💬 Discord</strong>
          <p className="muted small">
            In Discord: Server settings → Integrations → Webhooks → New webhook → Copy webhook URL.
          </p>
          <form
            className="row-form"
            onSubmit={(e) => {
              e.preventDefault();
              save.mutate();
            }}
          >
            <input
              className="input grow"
              type="password"
              autoComplete="off"
              placeholder="https://discord.com/api/webhooks/…"
              value={webhook}
              onFocus={() => webhook === SECRET_MASK && setWebhook("")}
              onChange={(e) => setWebhook(e.target.value)}
              aria-label="Discord webhook URL"
            />
            <button className="btn small primary" disabled={save.isPending || webhook === SECRET_MASK}>
              Save
            </button>
          </form>
          {save.isError && <p className="error small">{save.error.message}</p>}
          {save.isSuccess && <p className="added-mark small">Saved.</p>}
        </div>
      </div>
      <p>
        <button className="btn small" onClick={() => test.mutate()} disabled={test.isPending}>
          {test.isPending ? "Sending…" : "Send a test alert"}
        </button>{" "}
        {test.data && (
          <span className="muted small">
            Discord: {test.data.discord} · Push: {test.data.push_sent} sent
            {test.data.push_failed > 0 && `, ${test.data.push_failed} failed`}
          </span>
        )}
        {test.isError && <span className="error small">{test.error.message}</span>}
      </p>
    </section>
  );
}
