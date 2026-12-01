import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { TeamSlotGrid } from './TeamSlotGrid';

describe('TeamSlotGrid', () => {
  it('always renders six slots, padding with empty ones', () => {
    render(<TeamSlotGrid members={[{ name: 'pikachu' }]} onSlotClick={() => {}} />);
    expect(screen.getAllByRole('button', { name: /Add Pokémon/ })).toHaveLength(5);
    expect(screen.getByText('Pikachu', { selector: '.team-slot-name' })).toBeInTheDocument();
  });

  it('calls onSlotClick with the index of an empty slot', async () => {
    const onSlotClick = vi.fn();
    render(<TeamSlotGrid members={[{ name: 'pikachu' }]} onSlotClick={onSlotClick} />);
    await userEvent.click(screen.getAllByRole('button', { name: /Add Pokémon/ })[0]);
    expect(onSlotClick).toHaveBeenCalledWith(1);
  });

  it('clears a filled slot without opening the picker', async () => {
    const onClear = vi.fn();
    const onSlotClick = vi.fn();
    render(
      <TeamSlotGrid
        members={[{ name: 'pikachu' }]}
        onSlotClick={onSlotClick}
        onClear={onClear}
      />,
    );
    await userEvent.click(screen.getByRole('button', { name: 'Remove Pikachu' }));
    expect(onClear).toHaveBeenCalledWith(0);
    expect(onSlotClick).not.toHaveBeenCalled();
  });

  it('is read-only when no click handler is given', () => {
    render(<TeamSlotGrid members={[{ name: 'pikachu' }]} />);
    expect(screen.queryByRole('button', { name: /Remove/ })).toBeNull();
    screen.getAllByRole('button', { name: /Add Pokémon/ }).forEach((b) => {
      expect(b).toBeDisabled();
    });
  });
});
