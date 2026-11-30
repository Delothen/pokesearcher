import { Link } from 'react-router';

export function NotFoundPage() {
  return (
    <div className="empty">
      <h1>Page not found</h1>
      <p>
        That page does not exist.{' '}
        <Link to="/">Go to the Pokémon search</Link>
      </p>
    </div>
  );
}
