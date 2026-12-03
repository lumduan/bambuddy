/**
 * Print options panel: Bambu Studio's "Auto Refill" (AMS filament backup) row, and the panel
 * opening by itself once the dialog has a single printer.
 */

import { describe, it, expect, vi, afterEach } from 'vitest';
import { screen, fireEvent, cleanup } from '@testing-library/react';
import { render } from '../utils';
import { PrintOptionsPanel } from '../../components/PrintModal/PrintOptions';
import { DEFAULT_PRINT_OPTIONS } from '../../components/PrintModal/types';
import type { AutoRefillControl } from '../../components/PrintModal/types';

afterEach(() => cleanup());

function panel(props: { autoRefill?: AutoRefillControl; defaultExpanded?: boolean } = {}) {
  return (
    <PrintOptionsPanel
      options={DEFAULT_PRINT_OPTIONS}
      onChange={vi.fn()}
      defaultExpanded={props.defaultExpanded ?? true}
      autoRefill={props.autoRefill}
    />
  );
}

const control = (over: Partial<AutoRefillControl> = {}): AutoRefillControl => ({
  state: false,
  pending: false,
  canToggle: true,
  onToggle: vi.fn(),
  ...over,
});

describe('PrintOptionsPanel: Auto Refill', () => {
  it('is hidden without a printer to apply it to', () => {
    render(panel());
    expect(screen.queryByTestId('print-option-auto-refill')).toBeNull();
  });

  it("shows the printer's setting and turns it on", () => {
    const c = control({ state: false });
    render(panel({ autoRefill: c }));
    const row = screen.getByTestId('print-option-auto-refill');
    const [off, on] = row.querySelectorAll('button');
    expect((off as HTMLButtonElement).disabled).toBe(true); // already off
    fireEvent.click(on);
    expect(c.onToggle).toHaveBeenCalledWith(true);
  });

  it('turns it off when it is on', () => {
    const c = control({ state: true });
    render(panel({ autoRefill: c }));
    const [off] = screen.getByTestId('print-option-auto-refill').querySelectorAll('button');
    fireEvent.click(off);
    expect(c.onToggle).toHaveBeenCalledWith(false);
  });

  it('cannot be toggled without permission or while a change is pending', () => {
    for (const over of [{ canToggle: false }, { pending: true }]) {
      const c = control(over);
      render(panel({ autoRefill: c }));
      const buttons = screen.getByTestId('print-option-auto-refill').querySelectorAll('button');
      buttons.forEach((b) => fireEvent.click(b));
      expect(c.onToggle).not.toHaveBeenCalled();
      cleanup();
    }
  });

  it('says so when the printer does not report it', () => {
    render(panel({ autoRefill: control({ state: null }) }));
    const row = screen.getByTestId('print-option-auto-refill');
    expect(row.querySelectorAll('button')).toHaveLength(0);
    expect(row.textContent).toMatch(/Unsupported on this printer/);
  });
});

describe('PrintOptionsPanel: opening by itself', () => {
  it('opens when the dialog later asks for it', () => {
    const { rerender } = render(panel({ defaultExpanded: false }));
    expect(screen.queryByText(/Timelapse/)).toBeNull();
    rerender(panel({ defaultExpanded: true }));
    expect(screen.getByText(/Timelapse/)).toBeDefined();
  });

  it('stays folded once the user folded it', () => {
    const { rerender } = render(panel({ defaultExpanded: false }));
    const header = screen.getByRole('button', { name: /Print Options/i });
    fireEvent.click(header); // open
    fireEvent.click(header); // fold again
    rerender(panel({ defaultExpanded: true }));
    expect(screen.queryByText(/Timelapse/)).toBeNull();
  });
});

describe('PrintOptionsPanel: First Layer Inspection', () => {
  it('is listed by default and hidden for printers without it', () => {
    const { rerender } = render(panel());
    expect(screen.getByText(/First Layer Inspection/)).toBeDefined();
    rerender(
      <PrintOptionsPanel options={DEFAULT_PRINT_OPTIONS} onChange={vi.fn()} defaultExpanded showLayerInspect={false} />,
    );
    expect(screen.queryByText(/First Layer Inspection/)).toBeNull();
    expect(screen.getByText(/Timelapse/)).toBeDefined();
  });
});
