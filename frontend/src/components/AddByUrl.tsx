import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { api } from "../api";
import type { SourceCandidate } from "../types";

/** Paste a website / feed / YouTube / Bluesky / arXiv link and pick from the feeds found behind it. */
export function AddByUrl({ onPick }: { onPick: (candidate: SourceCandidate) => void }) {
  const [url, setUrl] = useState("");
  const discover = useMutation({ mutationFn: (value: string) => api.discover(value) });

  return (
    <div className="add-by-url">
      <form
        className="row-form"
        onSubmit={(e) => {
          e.preventDefault();
          if (url.trim()) discover.mutate(url.trim());
        }}
      >
        <input
          className="input grow"
          placeholder="Paste a website or link, e.g. arstechnica.com, a YouTube channel, an arXiv listing"
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          aria-label="Website or feed link"
        />
        <button className="btn primary" disabled={!url.trim() || discover.isPending}>
          {discover.isPending ? "Looking…" : "Find feed"}
        </button>
      </form>
      {discover.isError && <p className="error small">{discover.error.message}</p>}
      {discover.isSuccess && (
        <ul className="candidates">
          {discover.data.candidates.map((c) => (
            <li key={`${c.type}:${JSON.stringify(c.config)}`} className="candidate">
              <div className="candidate-info">
                <strong>{c.name}</strong> <span className="chip">{c.type_display}</span>
                {c.description && <div className="muted small clamp">{c.description}</div>}
              </div>
              <button
                className="btn primary small"
                onClick={() => {
                  onPick(c);
                  discover.reset();
                  setUrl("");
                }}
              >
                Add…
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
