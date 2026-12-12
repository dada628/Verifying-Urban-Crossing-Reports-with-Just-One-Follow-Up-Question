// Post-freeze geographic audit with project annotations.
globalThis.OSM_TRANSFER = [
  {
    "city": "Cambridge",
    "source": "https://api.openstreetmap.org/api/0.6/notes.json?bbox=-0.150,52.17,0.18,52.23&closed=-1&limit=350",
    "sourceSha256": "54ad20a774f82b94bb9d7e90045205dc8cbaab9e97f7629b12734ad208741e24",
    "notes": [
      {
        "id": 5641074,
        "at": "2026-11-20 07:34:51 UTC",
        "lat": 52.1898646,
        "lon": 0.1341893,
        "text": "Can't answer \"What type of bollard is this?\" for https://osm.org/node/3791816397 (Bollard), via StreetComplete 64.1:\n\nThis bollard was taken away after cyclists hitting it",
        "accepted": [
          "ready"
        ],
        "thread": [
          {
            "at": "2026-11-28 10:47:04 UTC",
            "event": "closed",
            "text": "Thanks, I've removed it from the map"
          }
        ]
      },
      {
        "id": 5604923,
        "at": "2026-10-28 17:30:56 UTC",
        "lat": 52.2257306,
        "lon": 0.1536679,
        "text": "Unable to answer \"What is the widest gap one can pass through here?\" – Bollard – https://osm.org/node/21137569 via StreetComplete 63.4:\n\nThe bollards here just prevent cars from driving onto the pavement. There's lots of space to walk through\n\nAttached photo(s):\nhttps://streetcomplete.app/p/380660.jpg",
        "accepted": [
          "object"
        ],
        "thread": [
          {
            "at": "2026-10-28 21:03:28 UTC",
            "event": "commented",
            "text": "From the aerial imagery there is a line of 4 bollards that block the road from completing a loop. I think this is what street complete is referring too.\n\nThe reason for adding a max-width to a bollard in OSM is that it enables better routing for those in wheelchairs or mobility scooters I believe.\n\nThat being said thanks to your photo and aerial imagery its clear there is a path running parallel to the road.\n\nWould you be okay resolving this ticket now?"
          },
          {
            "at": "2026-10-28 21:37:25 UTC",
            "event": "commented",
            "text": "Yes, that's right. I didn't understand why the bollards appeared to restrict the footway in the map.\n\nI guess we could put a max-width that equals the width of the path. There are larger gaps between the bollards, but that end is a parking space, and when I was there today, there were cars that would have blocked any wheelchair trying sneak through there. That's functionally the same as not having bollards across the path.\n\nIs that what we do, or did you have a fancier modification in mind?\n(I haven't learned editing the map, yet.)"
          }
        ]
      },
      {
        "id": 2735526,
        "at": "2021-06-30 20:25:45 UTC",
        "lat": 52.2079946,
        "lon": 0.1196185,
        "text": "Used to be an entrance to Pearce Hostel to L of Primo Cycles & somekind of courtyard beyond",
        "accepted": [
          "object"
        ],
        "thread": [
          {
            "at": "2026-10-01 07:48:08 UTC",
            "event": "closed",
            "text": "There's a gate here that seems wide enough for a vehicle, so I added a gate and a driveway"
          }
        ]
      },
      {
        "id": 5538896,
        "at": "2026-09-25 14:33:22 UTC",
        "lat": 52.209644,
        "lon": 0.1362343,
        "text": "Unable to answer \"What is the width of the opening here?\" – Gate – https://osm.org/node/13744761166 via StreetComplete 60.3:\n\nThe locked gate blocks the whole opening",
        "accepted": [
          "review"
        ],
        "thread": [
          {
            "at": "2026-09-25 22:06:48 UTC",
            "event": "commented",
            "text": "The width of the opening in this case will usually be the width of the gate. What's the width of the gate?"
          }
        ]
      },
      {
        "id": 4799322,
        "at": "2025-06-10 18:39:06 UTC",
        "lat": 52.2265264,
        "lon": 0.1324993,
        "text": "Unable to answer \"What’s the surface here?\" – Foot Path – https://osm.org/way/1300360923 via StreetComplete 60.3:\n\nThe end of the lane is behind a gate\n\nAttached photo(s):\nhttps://streetcomplete.app/p/283608.jpg",
        "accepted": [
          "access",
          "review"
        ],
        "thread": [
          {
            "at": "2026-08-23 15:40:20 UTC",
            "event": "commented",
            "text": "Does anything need changing on the map here, or is just impossible to provide some extra information on what's already mapped?"
          },
          {
            "at": "2026-08-26 16:27:50 UTC",
            "event": "commented",
            "text": "Looks to me like the answer to the quest is \"concrete\" - assuming the photo is taken facing NW, and the tiny bit of concrete in the corner is the path to the house on which the note is set"
          },
          {
            "at": "2026-09-05 11:09:37 UTC",
            "event": "closed",
            "text": "I've added where I think the gate is, I think you can't see the path up to the door of number 32 in the photo so I'll close this note."
          }
        ]
      },
      {
        "id": 4978921,
        "at": "2025-09-25 14:42:19 UTC",
        "lat": 52.2126293,
        "lon": 0.1360866,
        "text": "No access to Cutter Ferry Close here\n\nvia StreetComplete 60.3\n\nAttached photo(s):\nhttps://streetcomplete.app/p/307072.jpg",
        "accepted": [
          "object"
        ],
        "thread": [
          {
            "at": "2026-08-03 21:25:47 UTC",
            "event": "commented",
            "text": "Is the map correct now there's a gate here? Or does access need cutting off from Lovers Walk too?"
          },
          {
            "at": "2026-08-26 16:24:16 UTC",
            "event": "commented",
            "text": "It looks to me like it's the gate and path that need to be deleted: https://www.openstreetmap.org/way/562035619\n\nThey were added 8 years ago, and the photo is much more recent. \n\nWe don't get much from the photo, but just from the shape of the kerbs it looks unlikely Lovers Walk is also blocked"
          },
          {
            "at": "2026-08-30 16:30:55 UTC",
            "event": "closed",
            "text": "I was looking at my mobile. The full field of view in the photo clearly shows Lovers Walk is unobstructed. I'll remove the path and gate"
          }
        ]
      },
      {
        "id": 4329062,
        "at": "2024-07-11 17:55:22 UTC",
        "lat": 52.2200702,
        "lon": 0.0998838,
        "text": "Unable to answer \"What surface does this road have?\" – Service Road – https://osm.org/way/4076073 via StreetComplete 58.2:\n\nNo access, blocked off by wooden construction fence.\n\nAttached photo(s):\nhttps://westnordost.de/p/223731.jpg",
        "accepted": [
          "time"
        ],
        "thread": [
          {
            "at": "2025-10-01 13:06:10 UTC",
            "event": "commented",
            "text": "still blocked?"
          },
          {
            "at": "2025-10-08 18:33:10 UTC",
            "event": "commented",
            "text": "this is still blocked yes."
          },
          {
            "at": "2026-05-29 13:09:37 UTC",
            "event": "commented",
            "text": "Unblocked today"
          },
          {
            "at": "2026-06-09 17:22:03 UTC",
            "event": "commented",
            "text": "It's open to pedestrians and cyclists only as there are concrete barriers blocking the entrance on Huntingdon Road. Possibly blocked at the other end too but couldn't see. It looks like it might open as a road (tarmacked with pavements either side) but it didnt look particularly wide so might be a bicycle/pedestrian cut-through?"
          },
          {
            "at": "2026-06-09 18:21:53 UTC",
            "event": "closed",
            "text": "Yes, it is blocked on both ends, I've adjusted the metadata for blocks and for the road to make sure it works correctly, allowing only pedestrian and cycling traffic."
          }
        ]
      },
      {
        "id": 4976451,
        "at": "2025-09-23 17:06:53 UTC",
        "lat": 52.2236113,
        "lon": 0.1350496,
        "text": "Unable to answer \"What surface does this road have?\" – Track / Land-Access Road – https://osm.org/way/56345911 via StreetComplete 60.3:\n\nThere's no road here. There's only a garden beyond that gate.\n\nAttached photo(s):\nhttps://streetcomplete.app/p/306828.jpg",
        "accepted": [
          "object"
        ],
        "thread": [
          {
            "at": "2025-10-01 11:01:48 UTC",
            "event": "closed",
            "text": "updated"
          }
        ]
      },
      {
        "id": 4790214,
        "at": "2025-06-04 17:06:18 UTC",
        "lat": 52.2259161,
        "lon": 0.1463971,
        "text": "Unable to answer \"What’s the surface here?\" – Foot Path – https://osm.org/way/192556655 via StreetComplete 60.3:\n\nThere's a locked gate preventing access from the south end\n\nAttached photo(s):\nhttps://streetcomplete.app/p/282282.jpg",
        "accepted": [
          "time",
          "access"
        ],
        "thread": [
          {
            "at": "2025-10-01 10:07:09 UTC",
            "event": "closed",
            "text": "added"
          }
        ]
      }
    ]
  },
  {
    "city": "Edinburgh",
    "source": "https://api.openstreetmap.org/api/0.6/notes.json?bbox=-3.24,55.93,-3.15,55.97&closed=-1&limit=350",
    "sourceSha256": "9bc399747d413dd2bd3f03b93e1e93be2cfa5af7ec79ff4b18f71aa1cf8df68f",
    "notes": [
      {
        "id": 5659407,
        "at": "2026-12-01 09:26:35 UTC",
        "lat": 55.9510651,
        "lon": -3.1691855,
        "text": "https://www.openstreetmap.org/node/638601\n\ngate within highway=tertiary .... \n\nis it basically always open? maybe it is access=permissive one?\n\non Mapillary and Big street view it is open",
        "accepted": [
          "time"
        ],
        "thread": [
          {
            "at": "2026-12-06 20:10:41 UTC",
            "event": "commented",
            "text": "Seems to be conditional\nhttps://www.historicenvironment.scot/visit/all/holyrood-park/roads-and-car-parks/\nwith additional closures for\n- events\n- ecological reasons\nhttps://www.reddit.com/r/Edinburgh/comments/10pvkp9/when_is_queens_drive_open_to_cars/"
          }
        ]
      }
    ]
  }
];
