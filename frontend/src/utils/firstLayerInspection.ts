/**
 * Which printers have Bambu's first-layer inspection (the X1 series' micro lidar).
 *
 * Source: Bambu Studio 02.09.02.62, resources/printers/<model>.json,
 * "support_first_layer_inspect": true only for BL-P001 (X1 Carbon), BL-P002 (X1) and C13
 * (X1E); false for the A1 (N2S), A1 mini (N1), P1P / P1S (C11 / C12), P2S and the H2 series.
 * Bambu Studio hides the option for the others; so does the print dialog.
 */
const SUPPORTED = new Set(['X1', 'X1C', 'X1CARBON', 'X1E', 'BLP001', 'BLP002', 'C13']);

/** true / false for a model Bambuddy knows; null when the model is missing (show the option). */
export function supportsFirstLayerInspection(model: string | null | undefined): boolean | null {
  if (!model) return null;
  const key = model.toUpperCase().replace(/^BAMBU\s*LAB\s*/, '').replace(/[\s_-]/g, '');
  return SUPPORTED.has(key);
}
