import { describe, it, expect, afterEach } from 'vitest';
import { compactHeaderBottom } from '../../utils/compactHeader';

afterEach(() => { document.body.innerHTML = ''; });

describe('compactHeaderBottom', () => {
  it('falls back to the old 56 px without a compact header (sidebar layout)', () => {
    expect(compactHeaderBottom()).toBe(56);
  });

  it("measures the header, which grows by the iPhone's top inset", () => {
    const header = document.createElement('header');
    header.className = 'compact-header';
    header.getBoundingClientRect = () => ({ bottom: 115, top: 0, left: 0, right: 393, width: 393, height: 115, x: 0, y: 0, toJSON: () => ({}) });
    document.body.appendChild(header);
    expect(compactHeaderBottom()).toBe(115);
  });

  it('ignores a header that is not laid out (0 px)', () => {
    const header = document.createElement('header');
    header.className = 'compact-header';
    document.body.appendChild(header); // jsdom: getBoundingClientRect is all zeros
    expect(compactHeaderBottom()).toBe(56);
  });
});
