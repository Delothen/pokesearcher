import type { CSSProperties } from 'react';
import { Link } from 'react-router';
import { pokemonDisplayName } from '../lib/slugLabel';
import { spriteChain, shinySprite, GAME_GEN } from '../lib/shared';
import { ItemIcon } from './ItemIcon';
import dynamaxImg from '../assets/dynamax.png';

interface EvoLabel {
  text?: string;
  sub?: string;
  item?: string;
  item_name?: string;
  item_sprite?: string;
  // The partner Pokémon a fusion is made with (shown under the item, e.g.
  // "Zekrom" under the DNA Splicers for Black Kyurem).
  partner?: string;
  move?: string;
  // The ability that drives a form change (Stance Change, Schooling,
  // Battle Bond…). Shown as a small text chip like the move labels.
  ability?: string;
  dynamax?: boolean;
  special?: boolean;
  title?: string;
  // A small icon rendered ahead of the label text (no link) — e.g. the
  // Zygarde Cube on the 10% ⇄ 50% arrow.
  icon?: string;
}

interface EvoLabelGroup {
  games: string[];
  labels: EvoLabel[];
}

interface EvoBranch {
  labels: EvoLabel[];
  label_groups?: EvoLabelGroup[];
  node: EvoNode;
  // The form toggles back and forth (⇄): a two-headed arrow, not a one-way
  // evolution arrow (Aegislash ⇄ Blade, Hoopa ⇄ Unbound, …).
  bidirectional?: boolean;
}

// Same naming as the Pokémon name above the sprite and the search suggestions.
const evoName = (n: { form?: string; slug: string; name: string }) =>
  pokemonDisplayName(n.form || n.slug) || n.name;

interface EvoNode {
  slug: string;
  q: string;
  form: string;
  name: string;
  sprite?: string;
  sprite_alt?: string;
  gen: number;
  mega?: boolean;
  regional?: boolean;
  gated?: boolean;
  current?: boolean;
  // Shown greyed out whatever game is selected (the Let's Go partner's line)
  greyed?: boolean;
  games: string[];
  branches?: EvoBranch[];
}

interface RingNode {
  name: string;
  slug: string;
  q: string;
  form: string;
  sprite?: string;
  sprite_alt?: string;
  gen: number;
  mega?: boolean;
  current?: boolean;
  greyed?: boolean;
  extra?: boolean;
  games: string[];
  left: string;
  top: string;
  x1?: string;
  y1?: string;
  x2?: string;
  y2?: string;
  lx?: string;
  ly?: string;
  labels?: EvoLabel[];
  label_groups?: EvoLabelGroup[];
}

// The tree the API returns is rooted at the Pokémon on screen: it is a node
// (slug / q / form / name / sprite / gen / games / branches) with two extra
// fields. `compact` lines (Eevee, Zygarde…) carry a positioned `ring` instead
// of the nested `branches`; `extra_lines` are side lines (regional forms).
// Zygarde's form diagram, drawn with the same building blocks as the other
// form-change trees: a 2×2 grid of the standard square form cards (the 10% /
// 50% forms and their Power-Construct counterparts, each pair joined by a
// two-way arrow), then the Complete form and its Mega to the right.
interface ZygardeNode {
  slug: string;
  q: string;
  form: string;
  name: string;
  sprite?: string;
  sprite_alt?: string;
  gen: number;
  mega?: boolean;
  current?: boolean;
  games: string[];
}

interface ZygardeData {
  nodes: {
    '10': ZygardeNode;
    '50': ZygardeNode;
    '10pc': ZygardeNode;
    '50pc': ZygardeNode;
    comp: ZygardeNode;
    mega: ZygardeNode;
  };
  // The labels for the three kinds of arrow: the Zygarde Cube (between each
  // pair), Power Construct (the PC forms → Complete), and the Zygardite
  // (Complete → Mega).
  cube: EvoLabel;
  pc: EvoLabel;
  mega: EvoLabel;
}

export interface EvolutionTree extends EvoNode {
  compact?: boolean;
  methods?: unknown[];
  extra_lines?: EvoNode[];
  // True when the side rows are stacked directly below the root with only
  // the normal spacing — no dashed separator (Tatsugiri's three forms).
  stacked_rows?: boolean;
  ring?: { height: string; root: RingNode; nodes: RingNode[]; extras: RingNode[] };
  zygarde?: ZygardeData;
  necrozma?: {
    nodes: { base: ZygardeNode; dusk: ZygardeNode; dawn: ZygardeNode; ultra: ZygardeNode };
    solar: EvoLabel;
    lunar: EvoLabel;
    ultra: EvoLabel;
  };
  // A form that never evolves (the Let's Go partner Pikachu / Eevee): the
  // tree is just that one Pokémon, and the page says it does not evolve.
  no_evolve?: boolean;
}

// A form / evolution card: client-side Link, or a plain disabled element for
// the Pokémon already on screen. Takes the spread props the cards build.
function NodeLink({
  to,
  children,
  ...rest
}: {
  to?: string;
  children: React.ReactNode;
  className?: string;
  style?: CSSProperties;
  title?: string;
  [k: string]: unknown;
}) {
  if (to) {
    return (
      <Link to={to} {...(rest as object)}>
        {children}
      </Link>
    );
  }
  return <div {...(rest as object)}>{children}</div>;
}

// An evolution condition (item / move / Dynamax / special) as a small chip.
function EvoLabelContent({ l }: { l: EvoLabel }) {
  return (
    <>
      {l.icon ? (
        <img
          className="evo-icon"
          src={l.icon}
          alt=""
          title={l.title}
          onError={(e) => {
            e.currentTarget.hidden = true;
          }}
        />
      ) : l.item ? (
        <>
          <Link
            className="evo-item"
            title={l.item_name}
            to={'/items?q=' + encodeURIComponent(l.item)}
          >
            <ItemIcon name={l.item} alt={l.item_name} />
          </Link>
          {l.partner ? <span className="evo-partner">{l.partner}</span> : null}
        </>
      ) : l.dynamax ? (
        <img className="evo-dynamax" src={dynamaxImg} alt="Dynamax" title={l.title} />
      ) : l.move ? (
        <Link
          className="evo-item evo-move"
          to={'/moves?q=' + encodeURIComponent(l.move)}
        >
          {l.text}
        </Link>
      ) : l.ability ? (
        <Link
          className="evo-item evo-ability"
          to={'/abilities?q=' + encodeURIComponent(l.ability)}
        >
          {l.ability}
        </Link>
      ) : null}
      {l.special ? (
        <>
          <Link className="evo-text evo-special" title={l.title} to={{ hash: '#tab-gameinfo' }}>
            {l.text}
          </Link>
          <Link className="evo-sub evo-special" to={{ hash: '#tab-gameinfo' }}>{l.sub}</Link>
        </>
      ) : (
        <>
          {l.text && !l.move ? <span className="evo-text">{l.text}</span> : null}
          {l.sub ? <span className="evo-sub">{l.sub}</span> : null}
        </>
      )}
    </>
  );
}

// The labels for a branch arrow: one group per set of games; only the group
// that contains the selected game is shown (else the first / newest).
function EvoLabels({
  labels,
  groups,
  gen,
}: {
  labels: EvoLabel[];
  groups?: EvoLabelGroup[];
  gen: string;
}) {
  let chosen: EvoLabel[] = labels;
  if (groups && groups.length) {
    chosen =
      groups.find((g) => g.games.includes(gen))?.labels || groups[0].labels;
  }
  return (
    <div className="evo-labels">
      {chosen.map((l, i) => (
        <span className="evo-label" key={i} title={l.title}>
          <EvoLabelContent l={l} />
        </span>
      ))}
    </div>
  );
}

// One node of the evolution line, plus the branches that grow from it.
function Node({
  node,
  gen,
  currentForm,
  shiny,
}: {
  node: EvoNode;
  gen: string;
  currentForm: string;
  shiny?: boolean;
}) {
  const g = GAME_GEN[gen] || 99;
  const inGame =
    !node.greyed &&
    (!gen ||
      (node.games.length ? node.games.includes(gen) : node.gen <= g));
  const here = node.form === currentForm;
  // Grey a node only when it is absent from the selected game AND it is not
  // the Pokémon on this page (that one is never greyed, mega or not).
  const unavailable = !inGame && !(node.current && !node.mega);
  const link =
    (inGame
      ? gen
      : node.greyed
        ? node.games.find((x) => x !== gen)
        : node.games[0]) || '';

  // The node's body (sprite + name), shared by the link and the plain
  // element so the two branches stay in sync.
  const nodeClass =
    'evo-node' +
    (node.current ? ' evo-current' : '') +
    (node.mega ? ' evo-mega' : '') +
    (unavailable ? ' unavailable' : '');
  const nodeBody = (
    <>
      {node.sprite && (() => {
        const sp = shinySprite(node.sprite, node.sprite_alt, shiny);
        return (
          <img
            key={shiny ? 's' : 'n'}
            className="evo-sprite"
            src={sp.src}
            alt=""
            loading="lazy"
            decoding="sync"
            onError={(e) => spriteChain(e.currentTarget, sp.alts)}
          />
        );
      })()}
      <span className="evo-name">
        {/* "Gigantamax Meowth": the Pokémon goes on its own line */}
        {evoName(node).startsWith('Gigantamax ') ? (
          <>
            Gigantamax
            <br />
            {evoName(node).slice('Gigantamax '.length)}
          </>
        ) : (
          evoName(node)
        )}
      </span>
    </>
  );
  // A non-current node navigates client-side (Link), so picking a pre-evo or
  // a form does not hard-reload the page; the current node is a plain element.
  const nodeEl = here ? (
    <div
      className={nodeClass}
      title={inGame ? '' : 'Not in this game'}
      aria-current="true"
      aria-disabled="true"
      tabIndex={-1}
    >
      {nodeBody}
    </div>
  ) : (
    <Link
      className={nodeClass}
      title={inGame ? '' : 'Not in this game'}
      to={
        '/search?q=' +
        encodeURIComponent(node.q) +
        (link ? '&game=' + encodeURIComponent(link) : '')
      }
    >
      {nodeBody}
    </Link>
  );
  return (
    <div className="evo-group">
      {nodeEl}
      {node.branches && node.branches.length > 0 && (
        <div className="evo-branches">
          {node.branches.map((b, i) => (
            <div className="evo-branch" key={i}>
              <div className="evo-arrow">
                <EvoLabels labels={b.labels} groups={b.label_groups} gen={gen} />
                <span
                  className={
                    'evo-arrow-glyph' +
                    (b.bidirectional ? ' two-way' : '')
                  }
                  aria-hidden="true"
                />
              </div>
              <Node node={b.node} gen={gen} currentForm={currentForm} shiny={shiny} />
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// The Let's Go partner Pikachu / Eevee: the normal evolution line, with the
// partner as the current node and everything it evolves into greyed out
// (even in Let's Go, where those Pokémon cannot be reached from the partner).
// Earlier stages (Pichu) keep their normal look.
const LETS_GO = 'lets-go-pikachu-lets-go-eevee';
export function partnerEvolutionTree(
  tree: EvolutionTree,
  partner: { form: string; sprite?: string; sprite_alt?: string },
  species: string,
): EvolutionTree {
  const grey = (n: EvoNode): EvoNode => ({
    ...n,
    current: false,
    greyed: true,
    branches: (n.branches || []).map((b) => ({ ...b, node: grey(b.node) })),
  });
  const root = {
    form: partner.form,
    q: partner.form,
    current: true,
    games: [LETS_GO],
    ...(partner.sprite
      ? { sprite: partner.sprite, sprite_alt: partner.sprite_alt }
      : {}),
  };
  const mark = (n: EvoNode): EvoNode =>
    n.slug === species && !n.mega && !n.regional
      ? {
          ...n,
          ...root,
          branches: (n.branches || []).map((b) => ({ ...b, node: grey(b.node) })),
        }
      : {
          ...n,
          current: false,
          branches: (n.branches || []).map((b) => ({ ...b, node: mark(b.node) })),
        };
  return {
    ...(mark(tree) as EvolutionTree),
    no_evolve: false,
    extra_lines: (tree.extra_lines || []).map(mark),
    ring: tree.ring && {
      ...tree.ring,
      root: { ...tree.ring.root, ...root },
      nodes: tree.ring.nodes.map((n) => ({ ...n, current: false, greyed: true })),
      extras: tree.ring.extras.map((n) => ({ ...n, current: false, greyed: true })),
    },
  };
}

// Where a ring label sits: beside the arrow (pushed off its middle, upwards or
// to the right) so it never covers the standard arrow glyph.
function ringLabelPos(n: RingNode, height: number): CSSProperties {
  const x1 = +(n.x1 || 0), y1 = +(n.y1 || 0);
  const x2 = +(n.x2 || 0), y2 = +(n.y2 || 0);
  const len = Math.hypot(x2 - x1, y2 - y1) || 1;
  let px = -(y2 - y1) / len, py = (x2 - x1) / len;   // perpendicular
  if (py > 0.05 || (Math.abs(py) <= 0.05 && px < 0)) { px = -px; py = -py; }
  const off = 5.5;
  const x = (x1 + x2) / 2 + px * off;
  const y = (y1 + y2) / 2 + py * off;
  return { left: x + '%', top: (y / height) * 100 + '%' };
}

// The Eevee-style ring: the base form in the middle, its evolutions around it.
function Ring({
  ring,
  gen,
  currentForm,
  species,
  title = 'Evolution',
  shiny,
}: {
  ring: NonNullable<EvolutionTree['ring']>;
  gen: string;
  currentForm: string;
  species: string;
  title?: string;
  shiny?: boolean;
}) {
  const all: (RingNode & { extra?: boolean })[] = [
    { ...ring.root, extra: false },
    ...ring.nodes,
    ...ring.extras,
  ];
  // How many evolutions are visible in this game (the middle Pokémon and its
  // Mega / Gigantamax forms don't count).
  const shown = all.filter(
    (n) =>
      !n.extra &&
      n.slug !== 'ring-root' &&
      (!gen || n.games.includes(gen)),
  ).length;

  return (
    <section className="evolution-section evo-ring-section">
      <h3>{title}</h3>
      <div
        className="evo-ring"
        style={{ aspectRatio: `100 / ${ring.height}` }}
      >
        {/* The standard → arrow glyph (as in every other evolution tree),
            laid on each spoke and rotated to point away from the middle. */}
        {[...ring.nodes, ...ring.extras].map((n, i) => {
          const x1 = +(n.x1 || 0), y1 = +(n.y1 || 0);
          const x2 = +(n.x2 || 0), y2 = +(n.y2 || 0);
          const angle = (Math.atan2(y2 - y1, x2 - x1) * 180) / Math.PI;
          const visible = !gen || n.greyed || n.games.includes(gen);
          return (
            <span
              key={'a' + i}
              className={'evo-arrow-glyph ring-arrow' + (n.greyed ? ' unavailable' : '')}
              style={{
                left: (x1 + x2) / 2 + '%',
                top: ((y1 + y2) / 2 / +ring.height) * 100 + '%',
                transform: `translate(-50%, -50%) rotate(${angle}deg)`,
                display: visible ? '' : 'none',
              }}
              aria-hidden="true"
            />
          );
        })}
        {all.map((n, i) => {
          const inGame = !n.greyed && (!gen || n.games.includes(gen));
          const here =
            n.form === currentForm || (n.slug === species && !n.mega && !n.extra);
          const linkGame = inGame ? gen : n.games[0] || '';
          return (
            <span
              key={'l' + i}
              className="ring-label"
              style={ringLabelPos(n, +ring.height)}
              hidden={gen ? !inGame && !n.greyed : false}
            >
              <EvoLabels
                labels={n.labels || []}
                groups={n.label_groups}
                gen={gen}
              />
            </span>
          );
        })}
        {all.map((n, i) => {
          const inGame = !n.greyed && (!gen || n.games.includes(gen));
          const here =
            n.form === currentForm || (n.slug === species && !n.mega && !n.extra);
          const linkGame = inGame ? gen : n.games[0] || '';
          return (
            <NodeLink
              key={'n' + i}
              className={
                'evo-node ring-node' +
                (i === 0 ? ' ring-root' : '') +
                (n.mega ? ' evo-mega' : '') +
                (here ? ' evo-current' : '') +
                (gen && !inGame ? ' unavailable' : '')
              }
              style={{ left: n.left + '%', top: n.top + '%' }}
              title={gen && !inGame ? 'Not in this game' : ''}
              {...(here
                ? {
                    'aria-current': 'true',
                    'aria-disabled': 'true',
                    tabIndex: -1,
                  }
                : {
                    to: '/search?q=' + encodeURIComponent(n.q) + (linkGame ? '&game=' + encodeURIComponent(linkGame) : ''),
                  })}
            >
              {n.sprite && (() => {
                const sp = shinySprite(n.sprite, n.sprite_alt, shiny);
                return (
                  <img
                    key={shiny ? 's' : 'n'}
                    className="evo-sprite"
                    src={sp.src}
                    alt=""
                    loading="lazy"
                    decoding="sync"
                    onError={(e) => spriteChain(e.currentTarget, sp.alts)}
                  />
                );
              })()}
              <span className="evo-name">{evoName(n)}</span>
            </NodeLink>
          );
        })}
      </div>
      <p className="empty" hidden={shown > 0}>
        None of these evolutions are in the selected game.
      </p>
    </section>
  );
}

// Zygarde's form diagram, built from the same parts as the other form-change
// trees (Aegislash, …): a 2×2 grid of the standard square form cards — the
// 10% / 50% forms on the left, their Power-Construct counterparts on the
// right, each pair joined by the two-way (⇄) arrow the other form trees use —
// and, to the right, the Complete form and its Mega Evolution.
function ZygardeDiagram({
  zygarde,
  gen,
  currentForm,
  title = 'Evolution',
  shiny,
}: {
  zygarde: NonNullable<EvolutionTree['zygarde']>;
  gen: string;
  currentForm: string;
  title?: string;
  shiny?: boolean;
}) {
  const { nodes, cube, pc, mega } = zygarde;
  // A standard form card, exactly like a node of the other form trees. Every
  // card is the same fixed square, so the long Power-Construct names and
  // Mega Zygarde all fit the same box.
  const card = (
    n: ZygardeNode,
    key: string,
    pos: 'top' | 'bottom' | '' = '',
  ) => {
    const inGame = !gen || n.games.includes(gen);
    const here = n.form === currentForm;
    const linkGame = inGame ? gen : n.games[0] || '';
    return (
      <NodeLink
        key={key}
        className={
          'evo-node zyg-node' +
          (n.mega ? ' evo-mega' : '') +
          (here ? ' evo-current' : '') +
          (gen && !inGame ? ' unavailable' : '') +
          (pos === 'top' ? ' zyg-node-top' : '') +
          (pos === 'bottom' ? ' zyg-node-bottom' : '')
        }
        title={gen && !inGame ? 'Not in this game' : ''}
        {...(here
          ? {
              'aria-current': 'true',
              'aria-disabled': 'true',
              tabIndex: -1,
            }
          : {
              to: '/search?q=' + encodeURIComponent(n.q) + (linkGame ? '&game=' + encodeURIComponent(linkGame) : ''),
            })}
      >
        {n.sprite && (() => {
          const sp = shinySprite(n.sprite, n.sprite_alt, shiny);
          return (
            <img
              key={shiny ? 's' : 'n'}
              className="evo-sprite"
              src={sp.src}
              alt=""
              loading="lazy"
              decoding="sync"
              onError={(e) => spriteChain(e.currentTarget, sp.alts)}
            />
          );
        })()}
        <span className="evo-name">{evoName(n)}</span>
      </NodeLink>
    );
  };
  // The Zygarde Cube, drawn on every arrow of the grid.
  const cubeImg = (
    <img
      className="evo-icon zyg-cube"
      src={cube.icon}
      alt=""
      title={cube.title}
      onError={(e) => {
        e.currentTarget.hidden = true;
      }}
    />
  );
  // A horizontal form arrow (10% ⇄ its Power-Construct form): the Zygarde
  // Cube above the standard two-way ⇄ glyph.
  const hArrow = (key: string) => (
    <div key={key} className="zyg-arrow zyg-arrow-h">
      {cubeImg}
      <span className="evo-arrow-glyph two-way" aria-hidden="true" />
    </div>
  );
  // A vertical form arrow (the 10% and 50% forms swap): the standard
  // two-way ↕ glyph, with the Zygarde Cube to its right.
  const vArrow = (key: string) => (
    <div key={key} className="zyg-arrow zyg-arrow-v">
      <span className="evo-arrow-glyph two-way-v" aria-hidden="true" />
      {cubeImg}
    </div>
  );
  // The arrow from a Power-Construct form to Zygarde Complete.
  const fanArrow = (key: string) => (
    <div key={key} className="zyg-fan-arrow">
      <span className="evo-arrow-glyph" aria-hidden="true" />
    </div>
  );
  const shown = Object.values(nodes).filter(
    (n) => !gen || n.games.includes(gen),
  ).length;

  return (
    <section className="evolution-section evo-zygarde-section">
      <h3>{title}</h3>
      <div className="evo-zygarde">
        {/* 2×2 grid (drawn as 3×3 with the arrows in between): the two 10%
            forms on the top row, the two 50% forms below, each pair joined
            by its Power-Construct form (→ / ← with the Zygarde Cube) and
            swapped by the 10% ⇄ 50% arrows (↓ ↑ side by side). */}
        <div className="zyg-grid">
          {card(nodes['10'], '10', 'top')}
          {hArrow('h-top')}
          {card(nodes['10pc'], '10pc', 'top')}
          {vArrow('v-left')}
          <span className="zyg-center" aria-hidden="true" />
          {vArrow('v-right')}
          {card(nodes['50'], '50', 'bottom')}
          {hArrow('h-bottom')}
          {card(nodes['50pc'], '50pc', 'bottom')}
        </div>
        {/* Beside the grid: the two Power-Construct forms both evolve into
            Complete — one arrow from each, the "under 50% HP" note between. */}
        <div className="zyg-fan">
          {fanArrow('fan-top')}
          <EvoLabels labels={[pc]} gen={gen} />
          {fanArrow('fan-bottom')}
        </div>
        {/* To the right: the Complete form (nearest the grid) Mega Evolves
            into Mega Zygarde (toward the edge). */}
        <div className="zyg-right">
          {card(nodes.comp, 'comp')}
          <div className="evo-arrow">
            <EvoLabels labels={[mega]} gen={gen} />
            <span className="evo-arrow-glyph" aria-hidden="true" />
          </div>
          {card(nodes.mega, 'mega')}
        </div>
      </div>
      <p className="empty" hidden={shown > 0}>
        None of these forms are in the selected game.
      </p>
    </section>
  );
}

// Necrozma's form diagram: the base form, the two fusions (Dusk Mane /
// Dawn Wings) and Ultra Necrozma, which both fusions turn into. Every arrow
// is the standard two-way (⇄) form arrow, with the item (and the partner
// Pokémon) above it. A 5-column grid; the base form and Ultra Necrozma span
// both rows, so each fusion has its own arrow in and out.
function NecrozmaDiagram({
  necrozma,
  gen,
  currentForm,
  title = 'Evolution',
  shiny,
}: {
  necrozma: NonNullable<EvolutionTree['necrozma']>;
  gen: string;
  currentForm: string;
  title?: string;
  shiny?: boolean;
}) {
  const { nodes, solar, lunar, ultra } = necrozma;
  const at = (col: number, row: string): CSSProperties => ({
    gridColumn: col,
    gridRow: row,
  });
  const card = (n: ZygardeNode, col: number, row: string) => {
    const inGame = !gen || n.games.includes(gen);
    const here = n.form === currentForm;
    const linkGame = inGame ? gen : n.games[0] || '';
    return (
      <NodeLink
        key={n.form}
        style={at(col, row)}
        className={
          'evo-node zyg-node' +
          (here ? ' evo-current' : '') +
          (gen && !inGame ? ' unavailable' : '')
        }
        title={gen && !inGame ? 'Not in this game' : ''}
        {...(here
          ? { 'aria-current': 'true', 'aria-disabled': 'true', tabIndex: -1 }
          : {
              to: '/search?q=' + encodeURIComponent(n.q) + (linkGame ? '&game=' + encodeURIComponent(linkGame) : ''),
            })}
      >
        {n.sprite && (() => {
          const sp = shinySprite(n.sprite, n.sprite_alt, shiny);
          return (
            <img
              key={shiny ? 's' : 'n'}
              className="evo-sprite"
              src={sp.src}
              alt=""
              loading="lazy"
              decoding="sync"
              onError={(e) => spriteChain(e.currentTarget, sp.alts)}
            />
          );
        })()}
        <span className="evo-name">{evoName(n)}</span>
      </NodeLink>
    );
  };
  const arrow = (key: string, label: EvoLabel, col: number, row: string) => (
    <div key={key} className="evo-arrow" style={at(col, row)}>
      <EvoLabels labels={[label]} gen={gen} />
      <span className="evo-arrow-glyph two-way" aria-hidden="true" />
    </div>
  );
  const shown = Object.values(nodes).filter(
    (n) => !gen || n.games.includes(gen),
  ).length;

  return (
    <section className="evolution-section evo-necrozma-section">
      <h3>{title}</h3>
      <div className="evo-necrozma">
        <div className="necro-grid">
          {card(nodes.base, 1, '1 / 3')}
          {arrow('a1', solar, 2, '1')}
          {arrow('a2', lunar, 2, '2')}
          {card(nodes.dusk, 3, '1')}
          {card(nodes.dawn, 3, '2')}
          {arrow('b1', ultra, 4, '1')}
          {arrow('b2', ultra, 4, '2')}
          {card(nodes.ultra, 5, '1 / 3')}
        </div>
      </div>
      <p className="empty" hidden={shown > 0}>
        None of these forms are in the selected game.
      </p>
    </section>
  );
}

// How many of a node's evolutions (its descendants, Mega forms excluded) are
// in the selected game. `inGameOnly` counts only the ones in the game.
function evoCount(n: EvoNode, gen: string, inGameOnly: boolean): number {
  const g = GAME_GEN[gen] || 99;
  let c = 0;
  for (const b of n.branches || []) {
    if (!b.node.mega) {
      const inGame =
        !gen ||
        (b.node.games.length ? b.node.games.includes(gen) : b.node.gen <= g);
      if (!inGameOnly || inGame) c += 1;
    }
    c += evoCount(b.node, gen, inGameOnly);
  }
  return c;
}

// The non-regional line with no evolution when a regional line does evolve
// (Farfetch'd, Qwilfish); null for every other tree.
export function noEvoLine(tree: EvolutionTree): EvoNode | null {
  if (!tree || tree.compact) return null;
  const lines: EvoNode[] = [tree, ...(tree.extra_lines || [])];
  if (lines.length < 2) return null;
  const dead = lines.find(
    (l) =>
      !l.regional && !l.mega && !(l.branches || []).length &&
      evoCount(l, '', false) === 0,
  );
  if (!dead) return null;
  return lines.some((l) => l !== dead && evoCount(l, '', false) > 0)
    ? dead
    : null;
}

// The section heading for a Pokémon's evolution area:
//   "Forms/Evolution" - it has forms (regional / Mega / form-change / the
//                       Form buttons) AND an evolution line
//   "Forms"           - a pure form tree (Hoopa, Kyurem, Terapagos...)
//   "Evolution"       - everything else
export function sectionTitle(
  tree: EvolutionTree | null | undefined,
  hasFormButtons: boolean,
  formTree: boolean,
): string {
  if (!tree) return formTree ? 'Forms' : 'Evolution';
  // Zygarde's diagram covers forms and the Cube / Complete change.
  if (tree.zygarde) return 'Forms/Evolution';
  // Necrozma: Ultra Burst is a Mega-style change, so it is just forms.
  if (tree.necrozma) return 'Forms';

  const nodes: { slug: string; form?: string; mega?: boolean; regional?: boolean }[] = [];
  const walk = (n: EvoNode) => {
    nodes.push(n);
    (n.branches || []).forEach((b) => walk(b.node));
  };
  walk(tree);
  (tree.extra_lines || []).forEach(walk);
  if (tree.ring) {
    nodes.push(tree.ring.root, ...tree.ring.nodes, ...tree.ring.extras);
  }

  const species = new Set(nodes.map((n) => n.slug));
  const hasEvolution = !tree.no_evolve && species.size > 1;
  // two nodes of one species with different forms = a form change in the tree
  const seen = new Map<string, string>();
  let formChange = false;
  for (const n of nodes) {
    const prev = seen.get(n.slug);
    if (prev !== undefined && prev !== (n.form || n.slug)) formChange = true;
    seen.set(n.slug, n.form || n.slug);
  }
  const hasForms =
    hasFormButtons ||
    formChange ||
    (tree.extra_lines || []).length > 0 ||
    nodes.some((n) => n.mega || n.regional);

  if (hasForms && hasEvolution) return 'Forms/Evolution';
  return formTree ? 'Forms' : 'Evolution';
}

// The evolution line (or, for a Pokémon with many evolutions, the ring).
// `gen` is the selected game; forms not in it are greyed out. `title` is the
// section heading — "Evolution" for a line, "Forms" for a pure form-change
// tree (Hoopa, Kyurem, Rotom…) that has no evolution of its own.
export function EvolutionTree({
  tree,
  gen,
  currentForm,
  species,
  title = 'Evolution',
  shiny,
}: {
  tree: EvolutionTree;
  gen: string;
  currentForm: string;
  species: string;
  title?: string;
  shiny?: boolean;
}) {
  if (!tree) return null;
  if (tree.compact && tree.zygarde) {
    return (
      <ZygardeDiagram
        zygarde={tree.zygarde}
        gen={gen}
        currentForm={currentForm}
        title={title}
        shiny={shiny}
      />
    );
  }
  if (tree.compact && tree.necrozma) {
    return (
      <NecrozmaDiagram
        necrozma={tree.necrozma}
        gen={gen}
        currentForm={currentForm}
        title={title}
        shiny={shiny}
      />
    );
  }
  if (tree.compact && tree.ring) {
    return (
      <Ring
        ring={tree.ring}
        gen={gen}
        currentForm={currentForm}
        species={species}
        title={title}
        shiny={shiny}
      />
    );
  }
  // The normal line, then any side lines (regional forms) drawn below it.
  // Farfetch'd / Qwilfish: the normal form has no evolution (Sirfetch'd /
  // Overqwil come from the regional form only), so its line is left out of
  // the Evolution area and the page says it does not evolve.
  const dead = noEvoLine(tree);
  const lines: EvoNode[] = [tree, ...(tree.extra_lines || [])].filter(
    (l) => l !== dead,
  );
  const noEvo = !!dead && dead.form === currentForm;
  // Lines sit in a grid of at most 3 columns: 1-3 lines in one row, 4 lines
  // as 2 x 2, 5+ lines in stacked rows of 3.
  // One column: every row is one form's evolution line (Meowth 3 rows,
  // Flabébé 5, ...)
  const cols = 1;
  return (
    <section className="evolution-section">
      <h3>{title}</h3>
      <div className="evo-tree">
        <div
          className="evo-lines"
          style={{ gridTemplateColumns: `repeat(${cols}, max-content)` }}
        >
          {lines.map((line, i) => (
            <div className="evo-line" key={i}>
              <Node node={line} gen={gen} currentForm={currentForm} shiny={shiny} />
            </div>
          ))}
        </div>
      </div>
      {noEvo && dead && <p className="empty">{evoName(dead)} does not evolve.</p>}
      {tree.no_evolve && <p className="empty">{evoName(tree)} does not evolve.</p>}
    </section>
  );
}
