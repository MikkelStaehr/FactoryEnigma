"use client";

import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import { Fragment, type ReactNode } from "react";

import type { SortDir, SortValue } from "@/lib/registers";

import styles from "./registers.module.css";

export interface Column<T> {
  key: string;
  label: string;
  title?: string;
  align?: "right";
  className?: string;
  /** The value the column sorts by; a column without one does not sort. */
  sort?: (row: T) => SortValue;
  render: (row: T) => ReactNode;
}

export interface Sort {
  key: string;
  dir: SortDir;
}

/** The next sort after a click on a column: its first direction, then the other. */
export function nextSort(current: Sort, key: string, first: SortDir = "asc"): Sort {
  if (current.key !== key) return { key, dir: first };
  return { key, dir: current.dir === "asc" ? "desc" : "asc" };
}

/** A calm table: sortable headers, a whole row to click, the selected row in orange,
 * and an optional open row below a row. */
export default function Table<T>({
  columns,
  rows,
  rowKey,
  sort,
  onSort,
  selected,
  onRow,
  rowState,
  open,
  renderOpen,
  footer,
  label,
}: {
  columns: Column<T>[];
  rows: T[];
  rowKey: (row: T) => string;
  sort: Sort;
  onSort: (key: string) => void;
  selected: string | null;
  onRow?: (row: T) => void;
  rowState?: (row: T) => { muted?: boolean };
  open?: string | null;
  renderOpen?: (row: T) => ReactNode;
  footer?: ReactNode;
  label: string;
}) {
  return (
    <div className={styles.tableWrap}>
      <table className={styles.table} aria-label={label}>
        <thead>
          <tr>
            {columns.map((c) => {
              const active = sort.key === c.key;
              return (
                <th
                  key={c.key}
                  data-align={c.align}
                  aria-sort={active ? (sort.dir === "asc" ? "ascending" : "descending") : undefined}
                  title={c.title}
                >
                  {c.sort ? (
                    <button className={styles.sortButton} data-active={active || undefined} onClick={() => onSort(c.key)}>
                      {c.label}
                      {active ? (
                        sort.dir === "asc" ? (
                          <ArrowUp size={11} strokeWidth={1.5} />
                        ) : (
                          <ArrowDown size={11} strokeWidth={1.5} />
                        )
                      ) : (
                        <ArrowUpDown size={11} strokeWidth={1.5} />
                      )}
                    </button>
                  ) : (
                    <span className={styles.headLabel}>{c.label}</span>
                  )}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const key = rowKey(row);
            const state = rowState?.(row) ?? {};
            const isOpen = open === key;
            return (
              <Fragment key={key}>
                <tr
                  id={`row-${key}`}
                  className={styles.row}
                  data-selected={selected === key || undefined}
                  data-muted={state.muted || undefined}
                  data-open={isOpen || undefined}
                  tabIndex={onRow ? 0 : undefined}
                  aria-expanded={renderOpen ? isOpen : undefined}
                  onClick={(e) => {
                    if ((e.target as HTMLElement).closest("a, button")) return;
                    onRow?.(row);
                  }}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && e.target === e.currentTarget) onRow?.(row);
                  }}
                >
                  {columns.map((c) => (
                    <td key={c.key} data-align={c.align} className={c.className}>
                      {c.render(row)}
                    </td>
                  ))}
                </tr>
                {isOpen && renderOpen && (
                  <tr className={styles.expanded}>
                    <td colSpan={columns.length}>{renderOpen(row)}</td>
                  </tr>
                )}
              </Fragment>
            );
          })}
        </tbody>
        {footer && <tfoot>{footer}</tfoot>}
      </table>
    </div>
  );
}
