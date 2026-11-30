import { ITEM_ICON_INDEX } from '../lib/showdownItems';

const SHEET = 'https://play.pokemonshowdown.com/sprites/itemicons-sheet.png?v1';
const POKEAPI =
  'https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/items/';

// An item's pixel icon from Pokémon Showdown's item sheet (24×24 cells, 16 per
// row). Items the sheet has no icon for fall back to PokeAPI's sprite, which
// is filed under a few different names.
export function ItemIcon({
  name, className = '', title, alt,
}: { name: string; className?: string; title?: string; alt?: string }) {
  const id = name.toLowerCase().replace(/[^a-z0-9]/g, '');
  const n = ITEM_ICON_INDEX[id];
  const label = alt ?? title ?? name.replace(/-/g, ' ');
  if (n) {
    return (
      <span
        className={'item-icon ' + className}
        role="img"
        aria-label={label}
        title={title}
        style={{
          backgroundImage: `url(${SHEET})`,
          backgroundPosition: `-${(n % 16) * 24}px -${Math.floor(n / 16) * 24}px`,
        }}
      />
    );
  }
  return (
    <img
      className={className}
      src={POKEAPI + name + '.png'}
      alt={label}
      title={title}
      loading="lazy"
      onError={(e) => {
        const img = e.currentTarget;
        // Items are sometimes only filed as --held, or --merge.
        if (!img.dataset.held) {
          img.dataset.held = '1';
          img.src = POKEAPI + name + '--held.png';
          return;
        }
        if (!img.dataset.merge) {
          img.dataset.merge = '1';
          img.src = POKEAPI + name + '--merge.png';
          return;
        }
        img.style.visibility = 'hidden';
      }}
    />
  );
}
