// Importance is a weight: 5 counts five times as much as 1.
export const IMPORTANCE_LEVELS = [1, 2, 3, 4, 5];

export function importanceText(n: number): string {
  if (n === 1) return "1 (lowest)";
  if (n === 5) return "5 (highest)";
  return String(n);
}

export function ImportanceOptions({ prefix = "" }: { prefix?: string }) {
  return (
    <>
      {IMPORTANCE_LEVELS.map((n) => (
        <option key={n} value={n}>
          {prefix}
          {importanceText(n)}
        </option>
      ))}
    </>
  );
}
