import { useRef, useState } from 'react'
import {
  flexRender,
  getCoreRowModel,
  getFilteredRowModel,
  getSortedRowModel,
  useReactTable,
  type ColumnDef,
  type Row,
  type SortingState,
} from '@tanstack/react-table'
import { useVirtualizer } from '@tanstack/react-virtual'
import { ArrowDown, ArrowUp, ChevronsUpDown, Copy } from 'lucide-react'
import { ContextMenu, type ContextMenuItem } from '@/components/ContextMenu'
import { cn } from '@/lib/utils'

export interface DataTableProps<T> {
  rows: T[]
  columns: ColumnDef<T, unknown>[]
  getRowId: (row: T) => string
  loading?: boolean
  filterPlaceholder?: string
  emptyText?: string
  /** Enter 或双击打开行详情。 */
  onOpenRow?: (row: T) => void
}

function cellText<T>(row: Row<T>, columnId: string): string {
  const value = row.getValue(columnId)
  return value === null || value === undefined ? '' : String(value)
}

async function copyText(text: string): Promise<void> {
  try {
    await navigator.clipboard?.writeText(text)
  } catch {
    // 剪贴板权限被拒时保持界面可用；用户可改用系统选择复制。
  }
}

/**
 * 共享虚拟数据表：TanStack Table 负责排序/筛选/列宽，TanStack Virtual 只渲染视口行。
 * 选中与键盘焦点按 row id 保存，虚拟行滚出视口后重新挂载仍能恢复。
 */
export function DataTable<T>({
  rows,
  columns,
  getRowId,
  loading = false,
  filterPlaceholder = '筛选…',
  emptyText = '暂无数据',
  onOpenRow,
}: DataTableProps<T>) {
  const scrollRef = useRef<HTMLDivElement>(null)
  const [sorting, setSorting] = useState<SortingState>([])
  const [globalFilter, setGlobalFilter] = useState('')
  const [selected, setSelected] = useState<{ rowId: string; columnId: string } | null>(null)
  const [contextMenu, setContextMenu] = useState<
    { x: number; y: number; row: Row<T>; columnId?: string } | null
  >(null)

  const table = useReactTable({
    data: rows,
    columns,
    state: { sorting, globalFilter },
    onSortingChange: setSorting,
    onGlobalFilterChange: setGlobalFilter,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getFilteredRowModel: getFilteredRowModel(),
    getRowId,
    columnResizeMode: 'onChange',
  })
  const tableRows = table.getRowModel().rows
  const virtualizer = useVirtualizer({
    count: tableRows.length,
    getScrollElement: () => scrollRef.current,
    estimateSize: () => 32,
    overscan: 10,
  })
  const virtualRows = virtualizer.getVirtualItems()
  const selectedRow = selected
    ? tableRows.find((row) => row.id === selected.rowId)
    : undefined
  const firstColumnId = table.getAllColumns()[0]?.id

  function moveSelection(delta: number): void {
    if (tableRows.length === 0 || !firstColumnId) return
    const current = selected
      ? tableRows.findIndex((row) => row.id === selected.rowId)
      : -1
    const next = Math.min(
      tableRows.length - 1,
      Math.max(0, current < 0 ? 0 : current + delta),
    )
    const row = tableRows[next]
    setSelected({
      rowId: row.id,
      columnId: selected?.columnId ?? firstColumnId,
    })
    virtualizer.scrollToIndex(next, { align: 'auto' })
  }

  function rowText(row: Row<T>): string {
    const header = row.getAllCells().map((cell) => cell.column.id).join('\t')
    const values = row.getAllCells().map((cell) => String(cell.getValue() ?? '')).join('\t')
    return `${header}\n${values}`
  }

  const contextMenuItems: ContextMenuItem[] = contextMenu
    ? [
        {
          id: 'copy-cell',
          label: '复制单元格',
          disabled: !contextMenu.columnId,
          onSelect: () => {
            if (contextMenu.columnId) void copyText(cellText(contextMenu.row, contextMenu.columnId))
          },
        },
        {
          id: 'copy-row',
          label: '复制行',
          onSelect: () => void copyText(rowText(contextMenu.row)),
        },
        {
          id: 'open-row',
          label: '打开详情',
          disabled: !onOpenRow,
          onSelect: () => onOpenRow?.(contextMenu.row.original),
        },
      ]
    : []

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <input
          type="search"
          name="table-filter"
          autoComplete="off"
          value={globalFilter}
          onChange={(event) => setGlobalFilter(event.target.value)}
          placeholder={filterPlaceholder}
          aria-label="筛选表格"
          className="h-8 min-w-40 flex-1 rounded-md border border-border bg-transparent px-2 text-xs focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
        />
        <button
          type="button"
          disabled={!selected || !selectedRow}
          onClick={() => selected && selectedRow && void copyText(cellText(selectedRow, selected.columnId))}
          className="inline-flex items-center gap-1 rounded-md border border-border px-2 py-1 text-xs hover:bg-muted disabled:opacity-50"
        >
          <Copy className="size-3" /> 复制单元格
        </button>
        <button
          type="button"
          disabled={!selectedRow}
          onClick={() => {
            if (!selectedRow) return
            void copyText(rowText(selectedRow))
          }}
          className="inline-flex items-center gap-1 rounded-md border border-border px-2 py-1 text-xs hover:bg-muted disabled:opacity-50"
        >
          <Copy className="size-3" /> 复制行
        </button>
        {loading && <span className="text-xs text-muted-foreground">加载中…</span>}
      </div>
      <div
        ref={scrollRef}
        role="region"
        aria-label="可排序、可筛选的数据表"
        tabIndex={0}
        onKeyDown={(event) => {
          if (event.key === 'ArrowDown') {
            event.preventDefault()
            moveSelection(1)
          } else if (event.key === 'ArrowUp') {
            event.preventDefault()
            moveSelection(-1)
          } else if (event.key === 'Enter' && selectedRow) {
            event.preventDefault()
            onOpenRow?.(selectedRow.original)
          }
        }}
        className="relative h-96 overflow-auto rounded-md border border-border focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
      >
        <table
          role="grid"
          aria-label="数据表"
          aria-rowcount={tableRows.length}
          className="block text-left text-xs"
          style={{ width: table.getTotalSize(), minWidth: '100%' }}
        >
          <thead className="sticky top-0 z-10 block bg-card">
            {table.getHeaderGroups().map((headerGroup) => (
              <tr key={headerGroup.id} role="row" className="flex w-full">
                {headerGroup.headers.map((header) => {
                  const sorted = header.column.getIsSorted()
                  return (
                    <th
                      key={header.id}
                      role="columnheader"
                      scope="col"
                      className="relative flex items-center border-b border-border px-2 py-2 font-medium"
                      style={{ width: header.getSize() }}
                    >
                      {header.isPlaceholder ? null : (
                        <button
                          type="button"
                          onClick={header.column.getToggleSortingHandler()}
                          className={cn(
                            'flex min-w-0 flex-1 items-center gap-1 text-left',
                            header.column.getCanSort() && 'hover:text-primary',
                          )}
                        >
                          <span className="truncate">
                            {flexRender(header.column.columnDef.header, header.getContext())}
                          </span>
                          {header.column.getCanSort() &&
                            (sorted === 'asc' ? (
                              <ArrowUp className="size-3 shrink-0" />
                            ) : sorted === 'desc' ? (
                              <ArrowDown className="size-3 shrink-0" />
                            ) : (
                              <ChevronsUpDown className="size-3 shrink-0 opacity-50" />
                            ))}
                        </button>
                      )}
                      {header.column.getCanResize() && (
                        <div
                          onMouseDown={header.getResizeHandler()}
                          onTouchStart={header.getResizeHandler()}
                          className="absolute right-0 top-0 h-full w-1 cursor-col-resize touch-none select-none bg-border/60"
                        />
                      )}
                    </th>
                  )
                })}
              </tr>
            ))}
          </thead>
          <tbody
            className="relative block"
            style={{ height: `${virtualizer.getTotalSize()}px` }}
          >
            {tableRows.length === 0 && (
              <tr role="row" className="flex w-full">
                <td className="px-2 py-3 text-muted-foreground">{emptyText}</td>
              </tr>
            )}
            {virtualRows.map((virtualRow) => {
              const row = tableRows[virtualRow.index]
              const active = selected?.rowId === row.id
              return (
                <tr
                  key={row.id}
                  role="row"
                  data-index={virtualRow.index}
                  aria-selected={active}
                  onClick={(event) => {
                    const cell = (event.target as HTMLElement).closest('td')
                    const columnId = cell?.getAttribute('data-column-id')
                    if (columnId) setSelected({ rowId: row.id, columnId })
                  }}
                  onDoubleClick={() => onOpenRow?.(row.original)}
                  onContextMenu={(event) => {
                    event.preventDefault()
                    const cell = (event.target as HTMLElement).closest('td')
                    const columnId = cell?.getAttribute('data-column-id') ?? firstColumnId
                    setSelected({ rowId: row.id, columnId: columnId ?? '' })
                    setContextMenu({ x: event.clientX, y: event.clientY, row, columnId: columnId ?? undefined })
                  }}
                  className={cn(
                    'absolute left-0 flex w-full border-b border-border/60',
                    active ? 'bg-muted' : 'hover:bg-muted/50',
                  )}
                  style={{ height: virtualRow.size, transform: `translateY(${virtualRow.start}px)` }}
                >
                  {row.getVisibleCells().map((cell) => (
                    <td
                      key={cell.id}
                      role="gridcell"
                      data-column-id={cell.column.id}
                      className={cn(
                        'flex items-center truncate px-2',
                        cell.column.id !== 'cluster_id' &&
                          cell.column.id !== 'feature_id' &&
                          cell.column.id !== 'symbol' &&
                          cell.column.id !== 'feature_key' &&
                          'justify-end tabular-nums',
                      )}
                      style={{ width: cell.column.getSize() }}
                    >
                      {flexRender(cell.column.columnDef.cell, cell.getContext())}
                    </td>
                  ))}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <ContextMenu
        open={contextMenu !== null}
        x={contextMenu?.x ?? 0}
        y={contextMenu?.y ?? 0}
        ariaLabel="表格行菜单"
        items={contextMenuItems}
        onClose={() => setContextMenu(null)}
      />
    </div>
  )
}
