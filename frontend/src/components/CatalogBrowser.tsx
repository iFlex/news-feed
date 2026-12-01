import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { presetFrom } from "../lib";
import type { CatalogEntry, CatalogPack, SourcePreset } from "../types";
import { Modal } from "./Modal";
import { SourceForm } from "./SourceForm";

export function CatalogBrowser() {
  const catalog = useQuery({ queryKey: ["catalog"], queryFn: api.catalog });
  const categories = useQuery({ queryKey: ["categories"], queryFn: api.categories });
  const types = useQuery({ queryKey: ["source-types"], queryFn: api.sourceTypes, staleTime: Infinity });
  const [query, setQuery] = useState("");
  const [group, setGroup] = useState<string | null>(null);
  const [adding, setAdding] = useState<SourcePreset | null>(null);

  if (catalog.isPending) return <p className="muted">Loading…</p>;
  if (catalog.isError) return <p className="error">{catalog.error.message}</p>;

  const q = query.trim().toLowerCase();
  const matches = (e: CatalogEntry) =>
    (!group || e.group === group) &&
    (!q || `${e.name} ${e.description} ${e.group} ${e.type_display}`.toLowerCase().includes(q));
  const visible = catalog.data.entries.filter(matches);
  const addedCount = catalog.data.entries.filter((e) => e.added_source_id !== null).length;

  return (
    <div>
      {catalog.data.packs.length > 0 && (
        <section className="catalog-group">
          <h2 className="section-title">Packs</h2>
          <p className="muted small">Add a whole set of sources in one click. The pack's category is created if needed.</p>
          <div className="catalog-grid packs">
            {catalog.data.packs.map((pack) => (
              <PackCard key={pack.id} pack={pack} />
            ))}
          </div>
        </section>
      )}

      <div className="catalog-controls">
        <input
          className="input grow"
          placeholder="Search the catalog, e.g. verge, arxiv, security, aviation…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          aria-label="Search the catalog"
        />
        <span className="muted small nowrap">
          {catalog.data.entries.length} sources · {addedCount} added
        </span>
      </div>
      <div className="group-chips" role="group" aria-label="Filter by topic">
        <button className={"group-chip" + (group === null ? " active" : "")} onClick={() => setGroup(null)}>
          All
        </button>
        {catalog.data.groups.map((g) => (
          <button key={g} className={"group-chip" + (group === g ? " active" : "")} onClick={() => setGroup(group === g ? null : g)}>
            {g}
          </button>
        ))}
      </div>

      {visible.length === 0 && (
        <p className="muted">
          Nothing matches. Try <Link to="/sources">adding it by website</Link> instead.
        </p>
      )}

      {catalog.data.groups.map((g) => {
        const entries = visible.filter((e) => e.group === g);
        if (entries.length === 0) return null;
        return (
          <section key={g} className="catalog-group">
            <h2 className="section-title">{g}</h2>
            <div className="catalog-grid">
              {entries.map((entry) => (
                <article key={entry.id} className={"catalog-card" + (entry.added_source_id !== null ? " is-added" : "")}>
                  <div className="catalog-card-head">
                    <strong>
                      {entry.name}
                      {entry.paywalled && (
                        <span className="paywall-badge" title="Requires a subscription to read in full">
                          {" "}
                          🔒
                        </span>
                      )}
                    </strong>
                    <span className="chip">{entry.type_display}</span>
                  </div>
                  {entry.description && <p className="catalog-card-desc">{entry.description}</p>}
                  <div className="catalog-card-foot">
                    {entry.added_source_id !== null ? (
                      <span className="added-mark">✓ Added</span>
                    ) : (
                      <button
                        className="btn primary small"
                        disabled={!types.data}
                        onClick={() => setAdding(presetFrom(entry, categories.data ?? []))}
                      >
                        + Add
                      </button>
                    )}
                  </div>
                </article>
              ))}
            </div>
          </section>
        );
      })}

      {adding && types.data && (
        <Modal title="Add source" onClose={() => setAdding(null)}>
          <SourceForm preset={adding} types={types.data} categories={categories.data ?? []} onDone={() => setAdding(null)} />
        </Modal>
      )}
    </div>
  );
}

function PackCard({ pack }: { pack: CatalogPack }) {
  const qc = useQueryClient();
  const add = useMutation({
    mutationFn: () => api.addPack(pack.id),
    onSuccess: () => {
      for (const key of ["catalog", "sources", "categories", "items"]) qc.invalidateQueries({ queryKey: [key] });
    },
  });
  const complete = pack.added_count >= pack.entry_count;
  return (
    <article className={"catalog-card pack-card" + (complete ? " is-added" : "")}>
      <div className="catalog-card-head">
        <strong>
          {pack.category_icon} {pack.name}
        </strong>
        <span className="chip">{pack.entry_count} sources</span>
      </div>
      <p className="catalog-card-desc">{pack.description}</p>
      <div className="catalog-card-foot pack-foot">
        <span className="muted small">
          {pack.added_count > 0 ? `${pack.added_count} already added · ` : ""}
          files under “{pack.category_name}”{pack.category_exists ? "" : " (new)"}
        </span>
        {complete ? (
          <span className="added-mark">✓ Added</span>
        ) : (
          <button className="btn primary small" disabled={add.isPending} onClick={() => add.mutate()}>
            {add.isPending ? "Adding…" : pack.added_count > 0 ? "+ Add the rest" : "+ Add pack"}
          </button>
        )}
      </div>
      {add.isSuccess && (
        <p className="small added-mark">
          Added {add.data.created_sources} sources
          {add.data.updated_sources > 0 && `, and filed ${add.data.updated_sources} you already had`}. They'll fetch within a minute.
        </p>
      )}
      {add.isError && <p className="error small">{add.error.message}</p>}
    </article>
  );
}
