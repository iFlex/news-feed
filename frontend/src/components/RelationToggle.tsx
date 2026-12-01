import type { Relation } from "../types";

const OPTIONS: { value: Relation | undefined; label: string }[] = [
  { value: undefined, label: "All" },
  { value: "by", label: "By them" },
  { value: "about", label: "About them" },
];

interface Props {
  value: Relation | undefined;
  onChange: (value: Relation | undefined) => void;
}

export function RelationToggle({ value, onChange }: Props) {
  return (
    <div className="segmented" role="group" aria-label="By or about">
      {OPTIONS.map((o) => (
        <button
          key={o.label}
          type="button"
          className={o.value === value ? "active" : ""}
          aria-pressed={o.value === value}
          onClick={() => onChange(o.value)}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}
