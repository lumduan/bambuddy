import { describe, it, expect } from 'vitest';
import { supportsFirstLayerInspection } from '../../utils/firstLayerInspection';

describe('supportsFirstLayerInspection', () => {
  it('is true for the X1 series, by name or model code', () => {
    for (const m of ['X1C', 'X1 Carbon', 'Bambu Lab X1 Carbon', 'X1', 'X1E', 'BL-P001', 'BL-P002', 'C13']) {
      expect(supportsFirstLayerInspection(m)).toBe(true);
    }
  });
  it('is false for printers without the lidar', () => {
    for (const m of ['A1', 'A1 Mini', 'N2S', 'N1', 'P1S', 'P1P', 'C11', 'C12', 'P2S', 'H2D', 'H2S']) {
      expect(supportsFirstLayerInspection(m)).toBe(false);
    }
  });
  it('is unknown without a model', () => {
    expect(supportsFirstLayerInspection(null)).toBeNull();
    expect(supportsFirstLayerInspection('')).toBeNull();
  });
});
