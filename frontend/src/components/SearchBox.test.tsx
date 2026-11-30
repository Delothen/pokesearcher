import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { PokemonEntry } from '../api/client';
import { SearchBox } from './SearchBox';

const mon = (name: string) => ({ name, sprite: 'x.png', games: [] }) as unknown as PokemonEntry;
const LIST = [mon('pikachu'), mon('charizard'), mon('bulbasaur')];

describe('SearchBox', () => {
  it('suggests matches as the user types and submits the picked slug', async () => {
    const onSearch = vi.fn();
    render(<SearchBox list={LIST} onSearch={onSearch} placeholder="Type" />);
    await userEvent.type(screen.getByPlaceholderText('Type'), 'pika');
    await userEvent.click(await screen.findByText('Pikachu'));
    expect(onSearch).toHaveBeenCalledWith('pikachu');
  });

  it('tolerates a typo', async () => {
    render(<SearchBox list={LIST} onSearch={() => {}} placeholder="Type" />);
    await userEvent.type(screen.getByPlaceholderText('Type'), 'charzard');
    expect(await screen.findByText('Charizard')).toBeInTheDocument();
  });

  it('says "No matches." for an unknown name', async () => {
    render(<SearchBox list={LIST} onSearch={() => {}} placeholder="Type" />);
    await userEvent.type(screen.getByPlaceholderText('Type'), 'zzzzzz');
    expect(await screen.findByText('No matches.')).toBeInTheDocument();
  });

  it('empties the field after a pick when clearAfterPick is set', async () => {
    render(<SearchBox list={LIST} onSearch={() => {}} placeholder="Type" clearAfterPick />);
    const input = screen.getByPlaceholderText('Type');
    await userEvent.type(input, 'bulb');
    await userEvent.click(await screen.findByText('Bulbasaur'));
    expect(input).toHaveValue('');
  });
});
