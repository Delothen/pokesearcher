import { expect, test } from '@playwright/test';

test('searching for a Pokémon shows its page', async ({ page }) => {
  await page.goto('/');
  await page.getByPlaceholder('Type a Pokémon name…').fill('pikach');
  // Typo-tolerant suggestion dropdown -> pick the suggestion.
  await page.locator('.suggestion-item', { hasText: 'Pikachu' }).first().click();

  await expect(page).toHaveURL(/\/search\?q=pikachu/);
  await expect(page.locator('h2.pokemon-title')).toContainText('Pikachu');
});

test('search, then add the Pokémon to a team', async ({ page }) => {
  await page.goto('/team/builder');
  await expect(page.getByRole('button', { name: /Add Pokémon/ })).toHaveCount(6);

  // The builder's search bar adds the pick to the first empty slot.
  await page.getByPlaceholder('Search for a Pokémon to add…').fill('pikach');
  await page.locator('.suggestion-item', { hasText: 'Pikachu' }).first().click();

  const filled = page.locator('.team-slot-filled');
  await expect(filled).toHaveCount(1);
  await expect(filled.first()).toContainText('Pikachu');
  await expect(page.getByRole('button', { name: /Add Pokémon/ })).toHaveCount(5);

  // Remove it again with the slot's ✕.
  await page.getByRole('button', { name: 'Remove Pikachu' }).click();
  await expect(page.locator('.team-slot-filled')).toHaveCount(0);
});
