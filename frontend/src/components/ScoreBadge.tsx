import { scoreColor } from "../format";

export default function ScoreBadge({ score }: { score: number | null }) {
  return (
    <span className={`score score-${scoreColor(score)}`}>
      {score === null ? "—" : Math.round(score)}
    </span>
  );
}
