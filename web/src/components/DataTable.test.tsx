import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { ColumnDef } from '@tanstack/react-table'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'
import { DataTable } from '@/components/DataTable'

interface Row {
  id: string
  value: number
}

const columns: ColumnDef<Row, unknown>[] = [
  { accessorKey: 'id', header: 'ID', size: 120 },
  {
    accessorKey: 'value',
    header: 'Value',
    size: 100,
    cell: ({ getValue }) => Number(getValue()).toFixed(2),
  },
]

const rows = Array.from({ length: 19_000 }, (_, index) => ({
  id: `gene-${index}`,
  value: index / 100,
}))

beforeAll(() => {
  if (!('ResizeObserver' in globalThis)) {
    globalThis.ResizeObserver = class {
      observe(): void {}
      unobserve(): void {}
      disconnect(): void {}
    } as unknown as typeof ResizeObserver
  }
  Object.defineProperty(HTMLElement.prototype, 'clientHeight', {
    configurable: true,
    get: () => 384,
  })
  Object.defineProperty(HTMLElement.prototype, 'clientWidth', {
    configurable: true,
    get: () => 800,
  })
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('DataTable', () => {
  it('19k 行下只渲染有界行数，并支持键盘与打开详情', async () => {
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({
      width: 800,
      height: 384,
      top: 0,
      left: 0,
      bottom: 384,
      right: 800,
      x: 0,
      y: 0,
      toJSON: () => ({}),
    } as DOMRect)
    const onOpenRow = vi.fn()
    render(
      <DataTable
        rows={rows}
        columns={columns}
        getRowId={(row) => row.id}
        onOpenRow={onOpenRow}
      />,
    )

    await waitFor(() => expect(document.querySelectorAll('tbody tr').length).toBeGreaterThan(0))
    expect(document.querySelectorAll('tbody tr').length).toBeLessThan(100)

    const region = screen.getByRole('region', { name: '可排序、可筛选的数据表' })
    fireEvent.keyDown(region, { key: 'ArrowDown' })
    const selected = document.querySelector('tbody tr[aria-selected="true"]')
    expect(selected).not.toBeNull()
    fireEvent.keyDown(region, { key: 'Enter' })
    expect(onOpenRow).toHaveBeenCalled()

    fireEvent.doubleClick(selected as HTMLElement)
    expect(onOpenRow).toHaveBeenCalledTimes(2)
  })
})
