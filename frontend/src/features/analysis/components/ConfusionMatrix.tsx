import { useId, useMemo, useState } from 'react'

/**
 * A reusable 2x2 confusion matrix.
 *
 * Counts are the source of truth. The normalized view divides each cell by its
 * **actual-class row total**, so every row sums to 100 % (a class with zero
 * actual samples is shown as a dash, not 0 %). Rows are actual classes and
 * columns are predicted classes.
 */
export function ConfusionMatrix({
  matrix,
  labels,
  dataset,
  sampleCount,
  unit,
  title = 'Confusion matrix',
}: {
  matrix: [[number, number], [number, number]]
  labels: [string, string]
  dataset?: string | null
  sampleCount?: number | null
  unit?: string | null
  title?: string
}) {
  const [normalized, setNormalized] = useState(false)
  const tableId = useId()

  const rows = useMemo(() => {
    return matrix.map((row, rowIndex) => {
      const total = row[0] + row[1]
      return {
        actual: labels[rowIndex],
        total,
        cells: row.map((value) => ({
          value,
          percentage: total > 0 ? (value / total) * 100 : null,
        })),
      }
    })
  }, [matrix, labels])

  const total = sampleCount ?? matrix.flat().reduce((sum, value) => sum + value, 0)

  return (
    <div className="confusion">
      <div className="confusion__head">
        <div>
          <strong>{title}</strong>
          <span className="confusion__meta">
            {dataset ? `${dataset} · ` : ''}
            {total.toLocaleString()} {unit || 'evaluated samples'}
          </span>
        </div>
        <button
          type="button"
          className="button button--ghost button--sm"
          onClick={() => setNormalized((value) => !value)}
          aria-pressed={normalized}
        >
          {normalized ? 'Show counts' : 'Show row %'}
        </button>
      </div>

      <table className="confusion__table" aria-labelledby={tableId}>
        <caption id={tableId} className="confusion__caption">
          Actual class (rows) against predicted class (columns)
        </caption>
        <thead>
          <tr>
            <th scope="col">Actual \ Predicted</th>
            {labels.map((label) => (
              <th scope="col" key={label}>
                {label}
              </th>
            ))}
            <th scope="col">Total</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row, rowIndex) => (
            <tr key={row.actual}>
              <th scope="row">{row.actual}</th>
              {row.cells.map((cell, columnIndex) => {
                const correct = rowIndex === columnIndex
                return (
                  <td
                    key={`${row.actual}-${labels[columnIndex]}`}
                    className={correct ? 'confusion__cell--correct' : 'confusion__cell--wrong'}
                  >
                    {normalized
                      ? cell.percentage == null
                        ? '—'
                        : `${cell.percentage.toFixed(1)}%`
                      : cell.value.toLocaleString()}
                  </td>
                )
              })}
              <td className="confusion__total">{row.total.toLocaleString()}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <div className="confusion__legend">
        <span>
          <span className="confusion__swatch confusion__swatch--correct" aria-hidden="true" />
          Correct
        </span>
        <span>
          <span className="confusion__swatch confusion__swatch--wrong" aria-hidden="true" />
          Incorrect
        </span>
        {normalized && <span>Percentages are of each actual-class row.</span>}
      </div>
    </div>
  )
}
