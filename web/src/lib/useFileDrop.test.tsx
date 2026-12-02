import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { useFileDrop } from '@/lib/useFileDrop'
import { DropOverlay } from '@/components/DropOverlay'

function Harness({ onFiles }: { onFiles: (files: File[]) => void }) {
  const drop = useFileDrop({
    accept: (file) => file.name.endsWith('.csv'),
    onFiles,
    rejectMessage: (file) => `不支持 ${file.name}`,
  })
  return (
    <div data-testid="zone" {...drop.handlers}>
      <DropOverlay active={drop.dragActive} />
      {drop.message && <p role="alert">{drop.message}</p>}
    </div>
  )
}

describe('useFileDrop', () => {
  it('拖入显示覆盖层，离开后消失', () => {
    render(<Harness onFiles={vi.fn()} />)
    const zone = screen.getByTestId('zone')
    fireEvent.dragEnter(zone)
    expect(screen.getByTestId('drop-overlay')).toBeInTheDocument()
    fireEvent.dragLeave(zone)
    expect(screen.queryByTestId('drop-overlay')).toBeNull()
  })

  it('接受的文件交给导入回调', async () => {
    const onFiles = vi.fn()
    render(<Harness onFiles={onFiles} />)
    const file = new File(['x'], 'data.csv', { type: 'text/csv' })
    fireEvent.drop(screen.getByTestId('zone'), { dataTransfer: { files: [file] } })
    await waitFor(() => expect(onFiles).toHaveBeenCalledWith([file]))
  })

  it('拒绝的文件给出明确提示且不导入', () => {
    const onFiles = vi.fn()
    render(<Harness onFiles={onFiles} />)
    const file = new File(['x'], 'notes.txt', { type: 'text/plain' })
    fireEvent.drop(screen.getByTestId('zone'), { dataTransfer: { files: [file] } })
    expect(screen.getByRole('alert')).toHaveTextContent('不支持 notes.txt')
    expect(onFiles).not.toHaveBeenCalled()
  })
})
