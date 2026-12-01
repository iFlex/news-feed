import { useEffect, useId, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { hierarchy, pack } from "d3-hierarchy";
import { colorFor, initials } from "../lib";
import type { MapArea, MapPerson, PeopleMap } from "../types";

type Datum =
  | { kind: "root"; children: Datum[] }
  | { kind: "area"; area: MapArea; children: Datum[] }
  | { kind: "person"; area: MapArea; person: MapPerson };

interface PersonNode {
  x: number;
  y: number;
  r: number;
  person: MapPerson;
  area: MapArea;
}
type ViewBox = [number, number, number, number];

function useElementWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    setWidth(el.clientWidth);
    const observer = new ResizeObserver((entries) => setWidth(entries[0].contentRect.width));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  return [ref, width] as const;
}

/**
 * Smoothly interpolates the SVG viewBox when zooming in/out of an area (when `zoomKey` changes).
 * Other target changes, like a resize re-laying out the map, apply immediately.
 */
function useAnimatedViewBox(target: ViewBox, zoomKey: unknown, duration = 450): ViewBox {
  const [current, setCurrent] = useState<ViewBox>(target);
  const currentRef = useRef(current);
  currentRef.current = current;
  const lastZoomKey = useRef(zoomKey);
  const [tx, ty, tw, th] = target;

  useEffect(() => {
    const from = currentRef.current;
    const to: ViewBox = [tx, ty, tw, th];
    const zooming = lastZoomKey.current !== zoomKey;
    lastZoomKey.current = zoomKey;
    if (from.every((v, i) => v === to[i])) return;
    if (!zooming || window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) {
      setCurrent(to);
      return;
    }
    let frame = 0;
    const start = performance.now();
    const tick = (now: number) => {
      const t = Math.min(1, (now - start) / duration);
      const eased = t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
      setCurrent(from.map((v, i) => v + (to[i] - v) * eased) as ViewBox);
      if (t < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [tx, ty, tw, th, zoomKey, duration]);

  return current;
}

export function BubbleMap({ data }: { data: PeopleMap }) {
  const navigate = useNavigate();
  const idPrefix = useId().replace(/:/g, "");
  const [containerRef, width] = useElementWidth<HTMLDivElement>();
  const [focusId, setFocusId] = useState<number | null>(null);
  const [hovered, setHovered] = useState<number | null>(null);

  const w = Math.max(320, Math.round(width));
  const h = Math.round(Math.max(380, Math.min(w, window.innerHeight - 220)));

  const root = useMemo(() => {
    const people = new Map<number, MapPerson>(data.people.map((p): [number, MapPerson] => [p.id, p]));
    const rootDatum: Datum = {
      kind: "root",
      children: data.areas.map(
        (area): Datum => ({
          kind: "area",
          area,
          children: area.members.flatMap((m): Datum[] => {
            const person = people.get(m.person_id);
            return person ? [{ kind: "person", area, person }] : [];
          }),
        }),
      ),
    };
    const tree = hierarchy<Datum>(rootDatum, (d) => (d.kind === "person" ? undefined : d.children))
      // Bubble area grows with recent activity, compressed so prolific posters don't dwarf everyone.
      .sum((d) => (d.kind === "person" ? 1 + Math.sqrt(d.person.recent_count) : 0))
      .sort((a, b) => (b.value ?? 0) - (a.value ?? 0));
    return pack<Datum>()
      .size([w, h])
      .padding((node) => (node.depth === 0 ? 14 : 5))(tree);
  }, [data, w, h]);

  const areaNodes = (root.children ?? []).filter((n) => n.data.kind === "area");
  const personNodes: PersonNode[] = root
    .leaves()
    .flatMap((n) =>
      n.data.kind === "person" ? [{ x: n.x, y: n.y, r: n.r, person: n.data.person, area: n.data.area }] : [],
    );
  const focus = areaNodes.find((n) => n.data.kind === "area" && n.data.area.id === focusId) ?? null;

  const pad = 10;
  const target: ViewBox = focus
    ? [focus.x - focus.r - pad, focus.y - focus.r - pad, (focus.r + pad) * 2, (focus.r + pad) * 2]
    : [0, 0, w, h];
  const viewBox = useAnimatedViewBox(target, focus ? focusId : null);
  const k = Math.min(w / viewBox[2], h / viewBox[3]); // screen pixels per SVG unit

  const openPerson = (id: number) => navigate(`/person/${id}`);

  return (
    <div className="bubble-map-wrap" ref={containerRef}>
      {focus && focus.data.kind === "area" && (
        <button className="btn small bubble-map-back" onClick={() => setFocusId(null)}>
          ← All areas
        </button>
      )}
      <svg
        className="bubble-map"
        width={w}
        height={h}
        viewBox={viewBox.join(" ")}
        onClick={() => setFocusId(null)}
        role="img"
        aria-label="People grouped by the areas they cover"
      >
        <defs>
          {personNodes.map((n, i) => (
            <clipPath key={i} id={`${idPrefix}-clip-${i}`}>
              <circle cx={n.x} cy={n.y} r={n.r} />
            </clipPath>
          ))}
        </defs>

        {areaNodes.map((n) => {
          if (n.data.kind !== "area") return null;
          const area = n.data.area;
          const isFocus = focus === n;
          return (
            <g
              key={area.id}
              className={"map-area" + (focus && !isFocus ? " faded" : "")}
              onClick={(e) => {
                e.stopPropagation();
                setFocusId(isFocus ? null : area.id);
              }}
            >
              <title>{`${area.name}: ${area.members.length} ${area.members.length === 1 ? "person" : "people"}`}</title>
              <circle
                cx={n.x}
                cy={n.y}
                r={n.r}
                fill={area.color}
                fillOpacity={0.1}
                stroke={area.color}
                strokeOpacity={0.55}
                strokeWidth={1.5 / k}
              />
            </g>
          );
        })}

        {personNodes.map((n, i) => {
          const p = n.person;
          const lit = hovered === p.id;
          const dim = hovered !== null && !lit;
          const showLabel = lit || n.r * k >= 30;
          return (
            <g
              key={`${n.area.id}-${p.id}`}
              className={"map-person" + (lit ? " lit" : "") + (dim ? " dim" : "") + (p.muted ? " muted" : "")}
              tabIndex={0}
              role="link"
              aria-label={`${p.name}, ${p.recent_count} posts in the last 30 days`}
              onMouseEnter={() => setHovered(p.id)}
              onMouseLeave={() => setHovered(null)}
              onFocus={() => setHovered(p.id)}
              onBlur={() => setHovered(null)}
              onClick={(e) => {
                e.stopPropagation();
                openPerson(p.id);
              }}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  openPerson(p.id);
                }
              }}
            >
              <title>{`${p.name}: ${p.recent_count} posts in 30 days${p.unread_count ? `, ${p.unread_count} unread` : ""}`}</title>
              <circle cx={n.x} cy={n.y} r={n.r} fill={colorFor(p.name)} />
              <text x={n.x} y={n.y} dy="0.35em" textAnchor="middle" className="map-initials" fontSize={n.r * 0.72}>
                {initials(p.name)}
              </text>
              {p.photo_url && (
                <image
                  href={p.photo_url}
                  x={n.x - n.r}
                  y={n.y - n.r}
                  width={n.r * 2}
                  height={n.r * 2}
                  clipPath={`url(#${idPrefix}-clip-${i})`}
                  preserveAspectRatio="xMidYMid slice"
                />
              )}
              <circle cx={n.x} cy={n.y} r={n.r} className="map-person-ring" strokeWidth={(lit ? 3 : 1.5) / k} />
              {p.unread_count > 0 && (
                <circle
                  cx={n.x + n.r * 0.72}
                  cy={n.y - n.r * 0.72}
                  r={Math.min(8 / k, Math.max(4 / k, n.r * 0.12))}
                  className="map-unread"
                  strokeWidth={2 / k}
                />
              )}
              {showLabel && (
                <text
                  x={n.x}
                  y={n.y + n.r + 13 / k}
                  textAnchor="middle"
                  className="map-person-label"
                  fontSize={12 / k}
                  strokeWidth={3 / k}
                >
                  {p.name}
                </text>
              )}
            </g>
          );
        })}

        {areaNodes.map((n) => {
          if (n.data.kind !== "area" || n.r * k < 44) return null;
          const fontSize = Math.min(16, Math.max(11, (n.r * k) / 9)) / k;
          return (
            <text
              key={`label-${n.data.area.id}`}
              x={n.x}
              y={n.y - n.r + fontSize * 1.7}
              textAnchor="middle"
              className={"map-area-label" + (focus && focus !== n ? " faded" : "")}
              fontSize={fontSize}
              strokeWidth={4 / k}
            >
              {`${n.data.area.icon} ${n.data.area.name}`.trim()}
            </text>
          );
        })}
      </svg>
      <p className="muted small bubble-map-hint">
        Bubble size shows activity over the last 30 days. Click an area to zoom in, or a person to open their profile.
        Hover someone to see every area they appear in.
      </p>
    </div>
  );
}
