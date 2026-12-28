import React from "react";
import { Bookmark, Check } from "lucide-react";
import { toast } from "sonner";
import { useChart } from "../contexts/ChartContext";

// Saves a match into the "Saved" section of the Matches page. It stays there
// until the user removes it or the match is over.
export default function AddToChartButton({ entry, className = "" }) {
  const { add, remove, has, count, max } = useChart();
  const id = entry?.match?.id;
  const active = id ? has(id) : false;

  const onClick = (e) => {
    e.preventDefault();
    e.stopPropagation();
    if (active) {
      remove(id);
      toast("Removed from Saved");
      return;
    }
    if (count >= max) {
      toast.error(`You can save up to ${max} matches`);
      return;
    }
    add(entry);
    toast.success("Saved");
  };

  return (
    <button
      type="button"
      onClick={onClick}
      data-testid={`save-match-${id}`}
      title={active ? "Remove from Saved" : "Save this match"}
      className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-md text-xs font-bold transition-colors ${
        active
          ? "bg-[#39FF14]/15 text-[#39FF14] border border-[#39FF14]/30"
          : "bg-white/5 text-zinc-300 border border-white/10 hover:bg-white/10 hover:text-white"
      } ${className}`}
    >
      {active ? <Check className="w-3.5 h-3.5" /> : <Bookmark className="w-3.5 h-3.5" />}
      {active ? "Saved" : "Save"}
    </button>
  );
}
