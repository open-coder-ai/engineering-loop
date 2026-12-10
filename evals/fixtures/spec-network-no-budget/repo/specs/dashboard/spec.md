# Spec feature: Dashboard widgets

- Source: the user's request · Date: 2026-12-10
- Production repo: example/webapp · Branch: loop/dashboard-widgets

## Goal
Show live weather, stock and news widgets on the dashboard page so a user sees them without leaving it.

## Requirements
| ID | Requirement | How it is tested (unit / integration / end-to-end) |
| --- | --- | --- |
| R1 | When the dashboard page loads, the weather widget fetches the forecast from the weather API and shows it within 2 s | integration |
| R2 | When the dashboard page loads, the stock widget fetches each watched ticker from the quotes API and shows its price within 2 s | integration |
| R3 | While the page is open, the news widget polls the news API every 30 s and shows the newest headline | integration |

## Not doing
- Widget layout editing.

## Size
normal · three widgets, each with its fetch
