import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { TypeBadge, TypeBadges } from './TypeBadge';

describe('TypeBadge', () => {
  it('shows the capitalised type with a type class', () => {
    render(<TypeBadge type="fire" />);
    const el = screen.getByText('Fire');
    expect(el).toHaveClass('type-badge', 'type-fire');
  });

  it('renders nothing for an empty type', () => {
    const { container } = render(<TypeBadge type="" />);
    expect(container).toBeEmptyDOMElement();
  });

  it('renders one badge per type', () => {
    render(<TypeBadges types={['water', 'flying']} />);
    expect(screen.getByText('Water')).toBeInTheDocument();
    expect(screen.getByText('Flying')).toBeInTheDocument();
  });
});
