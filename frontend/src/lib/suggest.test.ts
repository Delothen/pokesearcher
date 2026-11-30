import { describe, expect, it } from 'vitest';
import { pksScore } from './suggest';

describe('pksScore', () => {
  it('ranks an exact match above a prefix match', () => {
    expect(pksScore('pikachu', 'pikachu')).toBeGreaterThan(
      pksScore('pikachu-belle', 'pika'),
    );
  });

  it('ranks a prefix match above a typo match', () => {
    expect(pksScore('pikachu', 'pika')).toBeGreaterThan(
      pksScore('pikachu', 'pikahcu'),
    );
  });

  it('tolerates a one-letter typo on a longer query', () => {
    expect(pksScore('charizard', 'charzard')).toBeGreaterThan(0);
  });

  it('does not match unrelated names', () => {
    expect(pksScore('caterpie', 'pi')).toBe(0);
  });
});
