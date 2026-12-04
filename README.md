# PokéSearcher

## Why Did I Make This Website?

I created the website PokéSearcher because I often have to go through different pages or websites to find Pokémon stats, moves or sprites. Websites like Serebii and Bulbapedia have a lot of useful information, but it can take quite a few clicks to find the specific thing I need. I wanted to put this information in one place using a simple search bar and easy-to-use buttons. I also wanted to add a way to compare two Pokémon side by side, so I would not have to keep switching between tabs when comparing stats or building a team (the Pokémon Champions grind to Master Ball is real). Since I also want to be able to make a team quickly, I added a team builder too to put the info I found on the site into a real team that I can export into Pokémon Showdown to test before using it in Champions. 

## Features

- **Pokémon:** Search for a Pokémon and view its Pokédex information, types, stats and forms.

<img width="2556" height="1438" alt="image" src="https://github.com/user-attachments/assets/b8b7a795-88aa-48e0-83d7-714411f5c375" />

- **Moves:** Search for a move and view details such as its type, power, accuracy, PP and priority.

<img width="2559" height="1438" alt="image" src="https://github.com/user-attachments/assets/01494dec-baf3-41fc-b1c0-d6d94de794eb" />

- **Abilities:** Search for an ability and view its effect, the games it's in and the Pokémon that have it.

<img width="2559" height="1438" alt="image" src="https://github.com/user-attachments/assets/1b727f4a-55cd-4a47-9762-ab074b1617f9" />

- **Natures:** Search for a nature and see which stat it raises and lowers.

<img width="2559" height="1438" alt="image" src="https://github.com/user-attachments/assets/caab66be-4877-44fb-bb33-758592b26bbd" />

- **Items:** Search for an item and view its effect, the games it's in, its location and price.
  
<img width="2556" height="1438" alt="image" src="https://github.com/user-attachments/assets/fef3baca-1017-4014-9d2a-e9a39b8355f9" />

- **Sprites:** Find a Pokémon's sprite by searching for a Pokémon, which includes shiny sprites and alternate forms when available.
  
<img width="2559" height="1438" alt="image" src="https://github.com/user-attachments/assets/039b29e1-f4e7-423e-8cd0-d3d7db4ddf76" />

- **Compare:** Compare two Pokémon, moves, abilities or items side by side, making it much easier to compare while building a competitive team.

<img width="2559" height="1438" alt="image" src="https://github.com/user-attachments/assets/a0867b23-8653-4844-b7d9-1cb96a66fd1b" />

- **Saved Teams:** Save your teams so you can come back and edit them later. Requires an account to use this feature.
  
<img width="2556" height="1438" alt="image" src="https://github.com/user-attachments/assets/51e288cb-f9ef-4a5d-bfe4-ed90c5c4e9aa" />

- **Team Builder:** Build a team by picking a game (or "Anything Goes"), search for Pokémon to add, set its ability, item, nature, moves, IVs and EVs. The type coverage chart lets you know what types to look out for that your team is weak to.

<img width="2559" height="1438" alt="image" src="https://github.com/user-attachments/assets/ec40a530-f408-4457-adf3-4951e04c99c7" />

- **Community Teams:** Post your team for everyone to see, and you can browse, filter and check out people's teams. You can even rate teams, letting other people know how good they are.

<img width="2554" height="1438" alt="image" src="https://github.com/user-attachments/assets/6521bdd2-d893-4290-8e7d-29971afd4091" />

- **Saved:** Save game-specific or form-specific entries so they are easier to find again.

<img width="2559" height="1438" alt="image" src="https://github.com/user-attachments/assets/812e42c8-1ae0-4fa2-8c2f-8cca118751f0" />

- **Accounts and Profile:** Register and log in to keep your saved items and teams. The profile page lets you change your username, picture, email and password, or delete your account.

<img width="1280" height="719" alt="Screenshot 2026-11-30 021018" src="https://github.com/user-attachments/assets/eece6bb5-69d5-457c-9281-3b270fce7ae4" />

- **Search Filters and Suggestions:** Use filters and see suggestions while searching to make it easier to find Pokémon, items, moves, natures and abilities.

<img width="2559" height="1438" alt="image" src="https://github.com/user-attachments/assets/c3ce9a9d-f5d7-4859-ae03-3520d03904be" />

- **Search Saved:** Computer crashed? Internet went out? Jump right back in where you left off, with last search.

<img width="2557" height="1198" alt="image" src="https://github.com/user-attachments/assets/32a21014-7cae-45b9-8081-7b40b25aac97" />

- **Showdown Export:** Download your team as a .txt file and paste it straight into Showdown's team importer. No account required!

<img width="2556" height="1438" alt="image" src="https://github.com/user-attachments/assets/2d65c5f8-3099-4b12-945c-6c02a5dc3ca6" />

- **Share Links:** Share a team with a link. Anyone with the link can open a copy in their own Team Builder without touching yours.
  
<img width="2559" height="1438" alt="image" src="https://github.com/user-attachments/assets/552f031d-e9f5-4b4a-a0d2-c9bd058950a3" />

- **Responsive:** View the website from any aspect ratio, including on mobile.

<img width="748" height="1198" alt="image" src="https://github.com/user-attachments/assets/95a1a5cb-0402-4c64-97ca-93a4a81a0162" />

### Main page

The navigation bar lets me switch between the different sections, and the search field is where I can start looking up Pokémon information. There is even a light (Premier Ball) and dark (Luxury Ball) mode. Just hit the Ball image in the top-right corner beside the profile button to toggle between them.

<img width="2559" height="1438" alt="image" src="https://github.com/user-attachments/assets/f906025a-f03a-4833-8524-0fb2a20edcbf" />

<img width="1280" height="719" alt="Screenshot 2026-11-30 014932" src="https://github.com/user-attachments/assets/02da61b7-e01e-4f97-bedf-b20b5abfac3e" />

## Setup

You will need Python 3.12 or newer, Node.js (the version in `.nvmrc`, install it with `nvm install`) and an internet connection to run the application and load information from the APIs. The steps below are for Windows PCs only.

1. Extract the project ZIP and open PowerShell in the project folder.
2. Build the frontend. This writes the website into the backend folder so Django can serve it:

   ```powershell
   cd frontend
   npm ci
   npm run build
   cd ..
   ```

3. Create and activate a virtual environment in the backend folder:

   ```powershell
   cd backend
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

4. Install the required packages:

   ```powershell
   pip install -r requirements.txt
   ```

5. Create your local environment file by copying .env.example to .env:

   ```powershell
   Copy-Item .env.example .env
   ```

   The example values work for local development, so no editing should be required.

6. Prepare the database:

   ```powershell
   python manage.py migrate
   ```

7. Start the application:

   ```powershell
   python manage.py runserver
   ```

8. Open http://127.0.0.1:8000/ in your browser.

Want to change the frontend? Run `npm run dev` in the frontend folder (with the Django server still running) and open http://localhost:5173/ instead.

## Notes
Some pages can take a while to load due to the sheer amount of info needed to be pulled and loaded from the server database. Be a bit patient and give the site a second to load, it will respond at the very most after 10 seconds (for the Pokémon that The Pokémon Company loves to put in every game).

The website uses PokeAPI for Pokémon information. Some additional Pokémon information, such as Pokédex entries and move details, is retrieved from Bulbapedia. This source does not require API keys or any other separate API setup for this project. Only an internet connection is required.
