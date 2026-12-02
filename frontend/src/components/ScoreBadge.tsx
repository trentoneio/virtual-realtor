import { formatScore, scoreColor } from "../format";

export default function ScoreBadge({ score }: { score: number | null }) {
  return (
    <span className={`score score-${scoreColor(score)}`}>
      {formatScore(score)}
    </span>
  );
}
