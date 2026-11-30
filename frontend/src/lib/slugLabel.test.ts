import { describe, expect, it } from 'vitest';
import { pokemonDisplayName, slugLabel } from '../lib/slugLabel';

describe('pokemonDisplayName', () => {
  it.each([
    ['pikachu', 'Pikachu'],
    ['tatsugiri-curly', 'Tatsugiri (Curly)'],
    ['butterfree-gmax', 'Gigantamax Butterfree'],
    ['charizard-mega-x', 'Mega Charizard X'],
    ['zygarde-10', 'Zygarde (10%)'],
    ['zygarde-10-power-construct', 'Zygarde (10% Power Construct)'],
    ['zygarde-50-power-construct', 'Zygarde (50% Power Construct)'],
    ['rayquaza-primal', 'Primal Rayquaza'],
  ])('%s -> %s', (slug, label) => {
    expect(pokemonDisplayName(slug)).toBe(label);
  });

  it('returns an empty string unchanged', () => {
    expect(pokemonDisplayName('')).toBe('');
  });
});

describe('slugLabel', () => {
  it('space-joins multi-word item names', () => {
    expect(slugLabel('ability-shield', 'item')).toBe('Ability Shield');
  });

  it('moves a trailing damage class into parentheses', () => {
    expect(slugLabel('acid-downpour--physical', 'move')).toBe(
      'Acid Downpour (Physical)',
    );
  });
});
