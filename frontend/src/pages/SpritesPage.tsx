import { useEffect, useMemo, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router';
import {
  api,
  type PokemonEntry,
  type SpriteDetail,
} from '../api/client';
import { pageMemory } from '../lib/shared';
import { gameLabel } from '../lib/games';
import { pokemonDisplayName } from '../lib/slugLabel';
import { SearchBox } from '../components/SearchBox';
import { LastSearchChip } from '../components/LastSearchChip';
import { useAuth } from '../context/AuthContext';
import { FormToggle } from '../components/GameButtons';
import { Lightbox, type LightboxItem } from '../components/Lightbox';
import '../styles/pages/Sprites.css';

export function SpritesPage() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const q = (params.get('q') || '').trim();

  const [list, setList] = useState<PokemonEntry[]>([]);
  const [detail, setDetail] = useState<SpriteDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const { recordLastSearch } = useAuth();

  useEffect(() => {
    api
      .pokemonList()
      .then((d) => setList(d.sort((a, b) => a.name.localeCompare(b.name))))
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (!q) {
      setDetail(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    api
      .sprite(q)
      .then((d) => {
        if (!cancelled) setDetail(d);
      })
      .catch(() => {
        if (!cancelled) setDetail(null);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [q]);

  const onSearch = (name: string) => {
    recordLastSearch({ kind: 'sprite', name });
    navigate('/sprites?q=' + encodeURIComponent(name));
  };

  return (
    <section className="search-section">
      <h1>Search Pokémon Sprites</h1>
      <SearchBox
        list={list}
        initialValue={q}
        onSearch={onSearch}
        placeholder="Type a Pokémon name…"
      />
      <LastSearchChip
        kind="sprite"
        visible={!loading && !detail?.sprites?.length}
      />
      {loading && <p className="empty">Loading…</p>}
      {!loading && !detail && q && (
        <p className="empty">No sprites found for “{pokemonDisplayName(q)}”.</p>
      )}
      {detail?.sprites?.length && (
        <SpritesCard
          key={detail.pokemon_id || detail.pokemon_name || q}
          detail={detail}
          formName={pageMemory.get('form')}
        />
      )}
    </section>
  );
}

function SpritesCard({
  detail,
  formName,
}: {
  detail: SpriteDetail;
  formName: string;
}) {
  const [shiny, setShiny] = useState(
    () => localStorage.getItem('pks-shiny') === '1',
  );
  const forms = detail.forms || [];
  const [formIdx, setFormIdx] = useState(-1);
  const [lightbox, setLightbox] = useState<LightboxItem | null>(null);

  // Reopen the form the page was on before a refresh.
  useEffect(() => {
    if (!formName) return;
    const i = forms.findIndex((f) => f.name === formName && !f.current);
    if (i !== -1) setFormIdx(i);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [formName]);

  const activeForm = formIdx >= 0 && forms[formIdx] ? forms[formIdx] : null;
  // The searched Pokémon's own form button (highlighted while no other is picked).
  const currentIdx = forms.findIndex((f) => f.current);
  const sprites = activeForm
    ? activeForm.sprites
    : detail.sprites || [];
  const name = activeForm
    ? activeForm.name
    : detail.pokemon_name || '';
  const id = activeForm
    ? activeForm.name
    : detail.pokemon_id || detail.pokemon_name || '';

  const setSpritesShiny = (on: boolean) => {
    setShiny(on);
    localStorage.setItem('pks-shiny', on ? '1' : '0');
  };

  const grid = useMemo(
    () =>
      sprites.map((s) => ({
        game: s.game,
        normal: s.url,
        shiny: s.shiny || '',
      })),
    [sprites],
  );

  return (
    <article className="pokemon-card">
      <div className="pokemon-top sprites-top">
        <h2 id="sprites-title">
          Sprites for {pokemonDisplayName(name)}
        </h2>
        <div className="fav-right">
          <button
  type="button"
  className={'game-btn shiny-sq-btn' + (shiny ? ' active' : '')}
  title={shiny ? 'Shiny on — click for normal' : 'Show shiny'}
  aria-label="Shiny"
  aria-pressed={shiny}
  onClick={() => setSpritesShiny(!shiny)}
>
  ✨
</button>
        </div>
      </div>

      <div
        className={
          'sprites-body' + (forms.length ? ' has-forms' : '')
        }
      >
        {forms.length > 0 && (
          <FormToggle
            label="Forms"
            className="sprites-form-toggle"
            active={formIdx >= 0 ? String(formIdx) : String(currentIdx)}
            options={forms.map((f, i) => ({
              key: String(i),
              label: f.label,
            }))}
            onSelect={(k) =>
              setFormIdx(forms[Number(k)]?.current ? -1 : Number(k))
            }
          />
        )}
        <div className="sprite-grid">
          {grid.map((s, i) => {
            const hasShiny = !!s.shiny;
            const showing = shiny && hasShiny;
            const url = showing ? s.shiny : s.normal;
            const missing = shiny && !hasShiny;
            return (
              <div
                key={s.game + i}
                className={'sprite-item' + (missing ? ' no-shiny' : '')}
                onClick={() =>
                  setLightbox({ game: s.game, url: s.normal, shiny: s.shiny || undefined })
                }
              >
                <SpriteImg key={url} url={url} alt={gameLabel(s.game)} placeholder={name} />
                <span className="sprite-label">
                  {gameLabel(s.game)}
                  {missing ? ' · no shiny' : ''}
                </span>
              </div>
            );
          })}
        </div>
      </div>

      {lightbox && (
        <Lightbox
          item={lightbox}
          pokemonName={pokemonDisplayName(name)}
          pokemonId={id}
          shiny={shiny}
          setShiny={setSpritesShiny}
          favKind="sprite"
          favId={id + '-' + lightbox.game}
          favName={name}
          onClose={() => setLightbox(null)}
        />
      )}
    </article>
  );
}

function SpriteImg({ url, alt, placeholder }: { url: string; alt: string; placeholder: string }) {
  const [loadedUrl, setLoadedUrl] = useState('');
  // Keyed by url so a new sprite shows the name again until it has loaded, and
  // a cached image (already complete before onLoad could fire) hides the name
  // on the first render instead of waiting for an event.
  const loaded = loadedUrl === url;
  const ref = (el: HTMLImageElement | null) => {
    if (el && el.complete && el.naturalWidth && !loaded) setLoadedUrl(url);
  };
  return (
    <div className="sprite-frame">
      {!loaded && <span className="sprite-placeholder">{pokemonDisplayName(placeholder)}</span>}
      <img
        ref={ref}
        src={url}
        alt={alt}
        className={(/\.webp(\?|$)/.test(url) ? 'smooth ' : '') + (loaded ? '' : 'loading')}
        loading="lazy"
        onLoad={() => setLoadedUrl(url)}
        onError={() => setLoadedUrl(url)}
      />
    </div>
  );
}
