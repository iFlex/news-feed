import { useEffect, useRef, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { api } from "../api";
import type { Person, PlatformSuggestion, Suggestions } from "../types";

interface Props {
  person: Person;
  autoStart?: boolean;
  onChanged: (person: Person) => void;
}

const keyOf = (s: PlatformSuggestion) => `${s.platform}:${JSON.stringify(s.values)}`;

/** "Find their platforms": search books, papers, Bluesky and Wikidata, then add with one click. */
export function PlatformSuggestions({ person, autoStart = false, onChanged }: Props) {
  const [result, setResult] = useState<Suggestions | null>(null);
  const [added, setAdded] = useState<Set<string>>(new Set());
  const [hint, setHint] = useState("");
  const started = useRef(false);

  const search = useMutation({
    mutationFn: () => api.suggestions(person.id, hint.trim()),
    onSuccess: (data) => {
      setResult(data);
      setAdded(new Set());
    },
  });
  const add = useMutation({
    mutationFn: (s: PlatformSuggestion) => api.addIdentity(person.id, { platform: s.platform, values: s.values, include_keywords: [], exclude_keywords: [] }),
    onSuccess: (updated, s) => {
      setAdded((prev) => new Set(prev).add(keyOf(s)));
      onChanged(updated);
    },
  });
  const applyProfile = useMutation({
    mutationFn: (body: { photo_url?: string; bio?: string }) => api.updatePerson(person.id, body),
    onSuccess: onChanged,
  });

  useEffect(() => {
    if (autoStart && !started.current) {
      started.current = true;
      search.mutate();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoStart]);

  const remaining = (result?.suggestions ?? []).filter((s) => !added.has(keyOf(s)));
  const profile = result?.profile;
  const canUsePhoto = profile?.photo_url && !person.photo_url;
  const canUseBio = profile?.bio && !person.bio;

  return (
    <div className="suggestions">
      <form
        className="suggestions-head"
        onSubmit={(e) => {
          e.preventDefault();
          search.mutate();
        }}
      >
        <button className="btn" disabled={search.isPending}>
          {search.isPending ? "Searching…" : result ? "↻ Search again" : "✨ Find their platforms"}
        </button>
        <input
          className="input grow hint-input"
          placeholder="Who is this? e.g. 'The Big Short' or 'neuroscientist' (helps with common names)"
          value={hint}
          onChange={(e) => setHint(e.target.value)}
          aria-label="Hint to identify the person"
        />
      </form>
      <p className="muted small suggestions-sources">
        Searches Open Library (books), OpenAlex (papers), Bluesky and Wikidata (official website, YouTube…).
        {person.bio && " Their bio is used as a hint too."}
      </p>
      {search.isError && <p className="error small">{search.error.message}</p>}

      {result && (
        <div className="suggestion-panel">
          {(canUsePhoto || canUseBio) && profile && (
            <div className="profile-hint">
              {canUsePhoto && <img src={profile.photo_url!} alt="" referrerPolicy="no-referrer" />}
              <div className="grow">
                {canUseBio && <p className="small">{profile.bio}</p>}
                <button
                  className="btn small"
                  disabled={applyProfile.isPending}
                  onClick={() =>
                    applyProfile.mutate({
                      ...(canUsePhoto ? { photo_url: profile.photo_url! } : {}),
                      ...(canUseBio ? { bio: profile.bio } : {}),
                    })
                  }
                >
                  Use {canUsePhoto && canUseBio ? "photo and bio" : canUsePhoto ? "photo" : "bio"} from {profile.source}
                </button>
              </div>
            </div>
          )}

          {remaining.length === 0 ? (
            <p className="muted small">Nothing new found. Everything we could find is already added.</p>
          ) : (
            <>
              <ul className="suggestion-list">
                {remaining.map((s) => (
                  <li key={keyOf(s)} className="suggestion">
                    <span className="identity-icon" aria-hidden="true">
                      {s.icon}
                    </span>
                    <div className="grow candidate-info">
                      <strong>{s.label}</strong> <span className="chip">{s.platform_label}</span>
                      {s.matches_hint && <span className="chip match"> ✓ matches your hint</span>}
                      {s.detail && <div className="muted small clamp">{s.detail}</div>}
                      {s.source && <div className="muted small">via {s.source}</div>}
                    </div>
                    <button className="btn primary small" disabled={add.isPending} onClick={() => add.mutate(s)}>
                      Add
                    </button>
                  </li>
                ))}
              </ul>
              <p className="muted small">
                Check that each match is really them, since common names can match someone else.
              </p>
            </>
          )}
          {result.notes.map((n) => (
            <p key={n} className="muted small">
              {n}
            </p>
          ))}
          {add.isError && <p className="error small">{add.error.message}</p>}
        </div>
      )}
    </div>
  );
}
