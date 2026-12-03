# CG Tracker: EDMC plugin

A plugin for [Elite Dangerous Market Connector (EDMC)](https://github.com/EDCD/EDMarketConnector) that logs your deliveries to squadron **mock Community Goals** automatically. When you sell a CG commodity to an event carrier, the plugin reports it to the organizer's tracker, so you don't have to send screenshots.

## Requirements

- [EDMC](https://github.com/EDCD/EDMarketConnector/releases) 5.0 or newer, running while you play
- The **Server URL** and **Event code** for the event. You get both from the event organizer; they are not in this repo.

## Install

1. Download the latest `CGTracker.zip` from the [Releases](../../releases) page.
   *(Or use **Code → Download ZIP** on this page.)*
2. In EDMC, open **File → Settings → Plugins** and click **Open** to open your plugins folder.
3. Extract the zip into that folder. You should end up with a folder containing `load.py`, like this:
   ```
   plugins/
   └── CGTracker/
       └── load.py
   ```
   The folder name doesn't matter, but `load.py` must be directly inside it, not one level deeper.
4. Restart EDMC.

## Set up

1. In EDMC, open **File → Settings** and go to the **CG Tracker** tab.
2. Paste in the **Server URL** and **Event code** from the organizer.
3. Click **Send test delivery**. The status line should say a delivery was sent. Test entries never count toward totals.
4. Click **OK**.

The main EDMC window now has a **CG:** line showing the active CGs. Once you start delivering, it also shows how many tons you've sold this session.

## How it works

- The plugin watches your game journal for commodity sales (`MarketSell`).
- It only reports a sale when it's a CG commodity, sold to an event carrier, during the CG's time window. Everything else you sell is ignored.
- If you're offline or the server can't be reached, sales are saved to `pending.json` in the plugin folder and sent automatically later. Don't delete that file while it has entries in it.
- Duplicate reports are filtered on the server, so restarting EDMC or the game won't double-count anything.

### What gets sent

For each CG sale: your commander name and Frontier ID, the carrier, the commodity, the quantity, the price, and the time of the sale. Nothing else from your journal leaves your machine.

## Troubleshooting

| Status line says | Fix |
|---|---|
| `Set URL and event code in Settings` | Enter both in File → Settings → CG Tracker. |
| `Event code rejected` | Check the code with the organizer; it may have changed. |
| `Offline — retrying` / `N queued, retrying` | The server can't be reached right now. Leave EDMC running and the queue will send itself. |
| `Active CGs: none` | No CG is running right now, or it hasn't started yet. |
| No **CG:** line at all | The plugin didn't load. Make sure `load.py` sits directly inside a folder in `plugins/`, then check EDMC's log (File → Settings → Advanced → Open Log Folder). |

If a sale didn't show up, send the organizer a screenshot as a backup. Mention that the plugin missed it so it doesn't get counted twice.

## Updating

Download the new release and replace `load.py` in your plugin folder, then restart EDMC. Your settings and any queued sales are kept.
