import type { components } from "@/lib/api/schema";

// Public fields only, trimmed from the original R-04 Academic and General Training fixtures.
export const academicReadingFixture = {
  "id": "00000000-0000-4000-8000-000000000001",
  "test_id": "00000000-0000-4000-8000-000000000003",
  "module": "reading",
  "exam_type": "academic",
  "mode": "practice",
  "status": "in_progress",
  "current_section": 1,
  "deadline_at": null,
  "server_now": "2026-01-01T00:00:00Z",
  "answers": [],
  "sections": [
    {
      "section_no": 1,
      "started_at": null,
      "deadline_at": null,
      "instructions": "Read the passage and answer questions 1 to 13.",
      "passage": {
        "id": "4a7d0001-154b-4020-801b-000000000001",
        "section_no": 1,
        "title": "A small trial on a coastal roof",
        "glossary": null,
        "texts": [
          {
            "heading": null,
            "paragraphs": [
              {
                "label": "A",
                "text": "When the weather station at a coastal college was moved to a lower roof, its team used the chance to compare trays planted with moss. Each tray stood on felt pads rather than directly on the metal roof. The pads kept air moving underneath. The team put the sensors along the outer edge of each tray, where they could be reached without disturbing the plants."
              },
              {
                "label": "B",
                "text": "Half the trays sat above ceramic tiles, and half above a sheet of bare aluminium. The students took readings in the afternoon because by then the two surfaces had warmed at different rates. They logged the temperature with a portable meter and left the trays where they were until the next measurement."
              },
              {
                "label": "C",
                "text": "A storm interrupted the trial just as the moss began to spread. Three trays tipped over, and their readings were removed from the analysis. The researchers ran a second trial in spring with heavier trays. They treated the results as a local comparison, since shade and salt carried by the wind could differ at another site."
              }
            ]
          }
        ]
      },
      "groups": [
        {
          "id": "4a7d0001-154b-4020-801b-000000000002",
          "type": "matching_headings",
          "instructions": "Choose the best heading for each paragraph. Each heading may be used once.",
          "allow_reuse": false,
          "image_key": null,
          "n_correct": null,
          "options": [
            {
              "key": "i",
              "text": "Setting up trays for easy access"
            },
            {
              "key": "ii",
              "text": "Timing a comparison between surfaces"
            },
            {
              "key": "iii",
              "text": "Repeating a trial after a setback"
            },
            {
              "key": "iv",
              "text": "Detecting salt in the wind"
            },
            {
              "key": "v",
              "text": "Designing a new roof structure"
            }
          ],
          "template": null,
          "word_limit": null,
          "questions": [
            {
              "id": "4a7d0001-154b-4020-801b-000000000003",
              "number": 1,
              "type": "matching_headings",
              "prompt": {
                "item": "Paragraph A"
              }
            },
            {
              "id": "4a7d0001-154b-4020-801b-000000000004",
              "number": 2,
              "type": "matching_headings",
              "prompt": {
                "item": "Paragraph B"
              }
            },
            {
              "id": "4a7d0001-154b-4020-801b-000000000005",
              "number": 3,
              "type": "matching_headings",
              "prompt": {
                "item": "Paragraph C"
              }
            }
          ]
        },
        {
          "id": "4a7d0001-154b-4020-801b-000000000006",
          "type": "true_false_not_given",
          "instructions": "Do the statements agree with the information in the passage?",
          "allow_reuse": false,
          "image_key": null,
          "n_correct": null,
          "options": [
            {
              "key": "TRUE",
              "text": "True"
            },
            {
              "key": "FALSE",
              "text": "False"
            },
            {
              "key": "NOT_GIVEN",
              "text": "Not given"
            }
          ],
          "template": null,
          "word_limit": null,
          "questions": [
            {
              "id": "4a7d0001-154b-4020-801b-000000000007",
              "number": 4,
              "type": "true_false_not_given",
              "prompt": {
                "statement": "The weather station was relocated to a lower level."
              }
            },
            {
              "id": "4a7d0001-154b-4020-801b-000000000008",
              "number": 5,
              "type": "true_false_not_given",
              "prompt": {
                "statement": "The sensors were fitted at the centre of each tray."
              }
            },
            {
              "id": "4a7d0001-154b-4020-801b-000000000009",
              "number": 6,
              "type": "true_false_not_given",
              "prompt": {
                "statement": "The tiles came from a local factory."
              }
            },
            {
              "id": "4a7d0001-154b-4020-801b-00000000000a",
              "number": 7,
              "type": "true_false_not_given",
              "prompt": {
                "statement": "The students used equipment they could carry."
              }
            },
            {
              "id": "4a7d0001-154b-4020-801b-00000000000b",
              "number": 8,
              "type": "true_false_not_given",
              "prompt": {
                "statement": "The analysis included data from the fallen trays."
              }
            },
            {
              "id": "4a7d0001-154b-4020-801b-00000000000c",
              "number": 9,
              "type": "true_false_not_given",
              "prompt": {
                "statement": "The repeat trial lasted longer than the original trial."
              }
            }
          ]
        },
        {
          "id": "4a7d0001-154b-4020-801b-00000000000d",
          "type": "sentence_completion",
          "instructions": "Complete the sentences. Write no more than two words from the passage for each answer.",
          "allow_reuse": false,
          "image_key": null,
          "n_correct": null,
          "options": null,
          "template": null,
          "word_limit": {
            "max_words": 2,
            "allow_number": false
          },
          "questions": [
            {
              "id": "4a7d0001-154b-4020-801b-00000000000e",
              "number": 10,
              "type": "sentence_completion",
              "prompt": {
                "label": "The trays were raised from the metal surface on"
              }
            },
            {
              "id": "4a7d0001-154b-4020-801b-00000000000f",
              "number": 11,
              "type": "sentence_completion",
              "prompt": {
                "label": "The two surfaces compared were an aluminium sheet and a set of"
              }
            },
            {
              "id": "4a7d0001-154b-4020-801b-000000000010",
              "number": 12,
              "type": "sentence_completion",
              "prompt": {
                "label": "The students did their measuring in the"
              }
            },
            {
              "id": "4a7d0001-154b-4020-801b-000000000011",
              "number": 13,
              "type": "sentence_completion",
              "prompt": {
                "label": "The team repeated the study in"
              }
            }
          ]
        }
      ]
    },
    {
      "section_no": 2,
      "started_at": null,
      "deadline_at": null,
      "instructions": "Read the passage and answer questions 14 to 26.",
      "passage": {
        "id": "4a7d0001-154b-4020-801b-000000000012",
        "section_no": 2,
        "title": "Reusing heat at the Larch Street bakery",
        "glossary": null,
        "texts": [
          {
            "heading": null,
            "paragraphs": [
              {
                "label": "A",
                "text": "A small bakery on Larch Street once sent warm air from its ovens straight outside. A designer fitted a heat exchanger to the exhaust duct. The two air streams stay apart inside the unit, so crumbs and smells from the ovens cannot enter the bakery's packing room. The system starts before the first loaves emerge."
              },
              {
                "label": "B",
                "text": "The oven air passes through a mesh first. In the exchanger, heat crosses a thin wall to fresh intake air in sealed channels. The warmed intake air is directed towards the packing bench. The cooled oven air leaves through a chimney."
              },
              {
                "label": "C",
                "text": "The trial lasted six weeks. A meter by the door recorded electricity use. Staff entered opening hours in a workbook so the manager could compare similar days. The bakery closed for two afternoons to repair a drain, and the manager set those days aside."
              },
              {
                "label": "D",
                "text": "The exchanger worked without changing the oven settings. Cleaning the mesh took a brush and a few minutes. Because the shop had only collected data during autumn, the designer advised against using the trial to predict savings for a full year."
              }
            ]
          }
        ]
      },
      "groups": [
        {
          "id": "4a7d0001-154b-4020-801b-000000000013",
          "type": "mcq_single",
          "instructions": "Choose the correct answer.",
          "allow_reuse": false,
          "image_key": null,
          "n_correct": null,
          "options": [
            {
              "key": "A",
              "text": "To keep oven smells away from the packing area"
            },
            {
              "key": "B",
              "text": "To deliver crumbs to an outside tray"
            },
            {
              "key": "C",
              "text": "To cool the ovens before baking"
            },
            {
              "key": "D",
              "text": "To let the oven use the shop's indoor air"
            }
          ],
          "template": null,
          "word_limit": null,
          "questions": [
            {
              "id": "4a7d0001-154b-4020-801b-000000000014",
              "number": 14,
              "type": "mcq_single",
              "prompt": {
                "stem": "Why are the paths for the two air streams kept separate?"
              }
            }
          ]
        },
        {
          "id": "4a7d0001-154b-4020-801b-000000000015",
          "type": "mcq_single",
          "instructions": "Choose the correct answer.",
          "allow_reuse": false,
          "image_key": null,
          "n_correct": null,
          "options": [
            {
              "key": "A",
              "text": "Their electricity records had been erased."
            },
            {
              "key": "B",
              "text": "The shop was operating on an unusual schedule."
            },
            {
              "key": "C",
              "text": "A change to the oven temperature affected production."
            },
            {
              "key": "D",
              "text": "The packing bench was outdoors on those days."
            }
          ],
          "template": null,
          "word_limit": null,
          "questions": [
            {
              "id": "4a7d0001-154b-4020-801b-000000000016",
              "number": 15,
              "type": "mcq_single",
              "prompt": {
                "stem": "Why did the manager exclude two days from the comparison?"
              }
            }
          ]
        },
        {
          "id": "4a7d0001-154b-4020-801b-000000000017",
          "type": "mcq_single",
          "instructions": "Choose the correct answer.",
          "allow_reuse": false,
          "image_key": null,
          "n_correct": null,
          "options": [
            {
              "key": "A",
              "text": "The meter ran only when the oven was idle."
            },
            {
              "key": "B",
              "text": "The staff changed the measuring method each week."
            },
            {
              "key": "C",
              "text": "The measurements came from just one season."
            },
            {
              "key": "D",
              "text": "The mesh had never been cleaned."
            }
          ],
          "template": null,
          "word_limit": null,
          "questions": [
            {
              "id": "4a7d0001-154b-4020-801b-000000000018",
              "number": 16,
              "type": "mcq_single",
              "prompt": {
                "stem": "What makes the measurements unsuitable for an annual forecast?"
              }
            }
          ]
        },
        {
          "id": "4a7d0001-154b-4020-801b-000000000019",
          "type": "mcq_multi",
          "instructions": "Choose two answers.",
          "allow_reuse": false,
          "image_key": null,
          "n_correct": 2,
          "options": [
            {
              "key": "A",
              "text": "Number of items baked"
            },
            {
              "key": "B",
              "text": "Electricity consumption"
            },
            {
              "key": "C",
              "text": "Oven repair costs"
            },
            {
              "key": "D",
              "text": "Hours the bakery was open"
            },
            {
              "key": "E",
              "text": "Air temperature at the shop door"
            }
          ],
          "template": null,
          "word_limit": null,
          "questions": [
            {
              "id": "4a7d0001-154b-4020-801b-00000000001a",
              "number": 17,
              "type": "mcq_multi",
              "prompt": {
                "stem": "Which two kinds of information were recorded during the trial?"
              }
            },
            {
              "id": "4a7d0001-154b-4020-801b-00000000001b",
              "number": 18,
              "type": "mcq_multi",
              "prompt": {
                "stem": "Which two kinds of information were recorded during the trial?"
              }
            }
          ]
        },
        {
          "id": "4a7d0001-154b-4020-801b-00000000001c",
          "type": "table_completion",
          "instructions": "Complete the table. Write no more than two words from the passage for each answer.",
          "allow_reuse": false,
          "image_key": null,
          "n_correct": null,
          "options": null,
          "template": "| Feature | Trial detail |\n| --- | --- |\n| Part the heat exchanger was attached to | {{Q:4a7d0001-154b-4020-801b-00000000001d}} |\n| Room protected from oven smells | {{Q:4a7d0001-154b-4020-801b-00000000001e}} |\n| Trial duration | {{Q:4a7d0001-154b-4020-801b-00000000001f}} |\n| Mesh-cleaning tool | {{Q:4a7d0001-154b-4020-801b-000000000020}} |",
          "word_limit": {
            "max_words": 2,
            "allow_number": false
          },
          "questions": [
            {
              "id": "4a7d0001-154b-4020-801b-00000000001d",
              "number": 19,
              "type": "table_completion",
              "prompt": {
                "label": "Part the heat exchanger was attached to"
              }
            },
            {
              "id": "4a7d0001-154b-4020-801b-00000000001e",
              "number": 20,
              "type": "table_completion",
              "prompt": {
                "label": "Room protected from oven smells"
              }
            },
            {
              "id": "4a7d0001-154b-4020-801b-00000000001f",
              "number": 21,
              "type": "table_completion",
              "prompt": {
                "label": "Trial duration"
              }
            },
            {
              "id": "4a7d0001-154b-4020-801b-000000000020",
              "number": 22,
              "type": "table_completion",
              "prompt": {
                "label": "Mesh-cleaning tool"
              }
            }
          ]
        },
        {
          "id": "4a7d0001-154b-4020-801b-000000000021",
          "type": "flow_chart_completion",
          "instructions": "Complete the flow chart. Write no more than two words from the passage for each answer.",
          "allow_reuse": false,
          "image_key": null,
          "n_correct": null,
          "options": null,
          "template": "1. Filter the oven air through a {{Q:4a7d0001-154b-4020-801b-000000000022}}.\n2. Heat the incoming air in {{Q:4a7d0001-154b-4020-801b-000000000023}}.\n3. Send the incoming air towards the {{Q:4a7d0001-154b-4020-801b-000000000024}}.\n4. Vent the oven air through a {{Q:4a7d0001-154b-4020-801b-000000000025}}.",
          "word_limit": {
            "max_words": 2,
            "allow_number": false
          },
          "questions": [
            {
              "id": "4a7d0001-154b-4020-801b-000000000022",
              "number": 23,
              "type": "flow_chart_completion",
              "prompt": {
                "label": "Oven-air filter"
              }
            },
            {
              "id": "4a7d0001-154b-4020-801b-000000000023",
              "number": 24,
              "type": "flow_chart_completion",
              "prompt": {
                "label": "Incoming-air paths"
              }
            },
            {
              "id": "4a7d0001-154b-4020-801b-000000000024",
              "number": 25,
              "type": "flow_chart_completion",
              "prompt": {
                "label": "Warm-air destination"
              }
            },
            {
              "id": "4a7d0001-154b-4020-801b-000000000025",
              "number": 26,
              "type": "flow_chart_completion",
              "prompt": {
                "label": "Oven-air outlet"
              }
            }
          ]
        }
      ]
    },
    {
      "section_no": 3,
      "started_at": null,
      "deadline_at": null,
      "instructions": "Read the passage and answer questions 27 to 40.",
      "passage": {
        "id": "4a7d0001-154b-4020-801b-000000000026",
        "section_no": 3,
        "title": "When has a tidal channel moved?",
        "glossary": null,
        "texts": [
          {
            "heading": null,
            "paragraphs": [
              {
                "label": "A",
                "text": "A map drawn after a storm can show a tidal channel in an unfamiliar place. I favour observing the same stretch on several days. A single survey should not be taken as proof that the channel has moved, because a patch of shallow water can look like a new bank."
              },
              {
                "label": "B",
                "text": "The simplest gauge uses a fixed post at the water's edge. A hinged arm reaches out towards the channel. A float hangs from the outer end, and a scale runs down the upright part of the gauge. In my view, a volunteer can learn to read it without specialist training."
              },
              {
                "label": "C",
                "text": "At each visit, the team checks the gauge against a marker on the path. The observer records the water level in a notebook before taking a photograph. If mud hides part of the bank, the observer adds a note in the margin and ties a ribbon beside the part that is still visible."
              },
              {
                "label": "D",
                "text": "The coastal office publishes a map with an uncertainty band around the estimated channel edge. I would keep that band even in a map for casual visitors. Good evidence of a change would justify another field visit before anyone moves a marker."
              }
            ]
          }
        ]
      },
      "groups": [
        {
          "id": "4a7d0001-154b-4020-801b-000000000027",
          "type": "yes_no_not_given",
          "instructions": "Do the claims agree with the writer's views?",
          "allow_reuse": false,
          "image_key": null,
          "n_correct": null,
          "options": [
            {
              "key": "YES",
              "text": "Yes"
            },
            {
              "key": "NO",
              "text": "No"
            },
            {
              "key": "NOT_GIVEN",
              "text": "Not given"
            }
          ],
          "template": null,
          "word_limit": null,
          "questions": [
            {
              "id": "4a7d0001-154b-4020-801b-000000000028",
              "number": 27,
              "type": "yes_no_not_given",
              "prompt": {
                "statement": "The writer prefers observers to revisit the same area."
              }
            },
            {
              "id": "4a7d0001-154b-4020-801b-000000000029",
              "number": 28,
              "type": "yes_no_not_given",
              "prompt": {
                "statement": "The writer considers one survey sufficient to prove a change in the channel's position."
              }
            },
            {
              "id": "4a7d0001-154b-4020-801b-00000000002a",
              "number": 29,
              "type": "yes_no_not_given",
              "prompt": {
                "statement": "The writer favours using recycled wood when making the gauge."
              }
            },
            {
              "id": "4a7d0001-154b-4020-801b-00000000002b",
              "number": 30,
              "type": "yes_no_not_given",
              "prompt": {
                "statement": "The writer thinks beginners can learn to take a reading."
              }
            },
            {
              "id": "4a7d0001-154b-4020-801b-00000000002c",
              "number": 31,
              "type": "yes_no_not_given",
              "prompt": {
                "statement": "The writer would remove the uncertainty band from a visitor map."
              }
            },
            {
              "id": "4a7d0001-154b-4020-801b-00000000002d",
              "number": 32,
              "type": "yes_no_not_given",
              "prompt": {
                "statement": "The writer thinks a follow-up visit should be led by the coastal office."
              }
            }
          ]
        },
        {
          "id": "4a7d0001-154b-4020-801b-00000000002e",
          "type": "summary_completion_bank",
          "instructions": "Complete the summary using the word bank. Use each option at most once.",
          "allow_reuse": false,
          "image_key": null,
          "n_correct": null,
          "options": [
            {
              "key": "A",
              "text": "ribbon"
            },
            {
              "key": "B",
              "text": "notebook"
            },
            {
              "key": "C",
              "text": "sand"
            },
            {
              "key": "D",
              "text": "marker"
            },
            {
              "key": "E",
              "text": "photograph"
            },
            {
              "key": "F",
              "text": "margin"
            },
            {
              "key": "G",
              "text": "bucket"
            }
          ],
          "template": "Start by checking the gauge against a {{Q:4a7d0001-154b-4020-801b-00000000002f}}. Log the level in a {{Q:4a7d0001-154b-4020-801b-000000000030}}, then take a {{Q:4a7d0001-154b-4020-801b-000000000031}}. When the bank is hard to see, use the {{Q:4a7d0001-154b-4020-801b-000000000032}} for a written remark and a {{Q:4a7d0001-154b-4020-801b-000000000033}} to mark the visible area.",
          "word_limit": null,
          "questions": [
            {
              "id": "4a7d0001-154b-4020-801b-00000000002f",
              "number": 33,
              "type": "summary_completion_bank",
              "prompt": {
                "label": "Reference point"
              }
            },
            {
              "id": "4a7d0001-154b-4020-801b-000000000030",
              "number": 34,
              "type": "summary_completion_bank",
              "prompt": {
                "label": "Level record"
              }
            },
            {
              "id": "4a7d0001-154b-4020-801b-000000000031",
              "number": 35,
              "type": "summary_completion_bank",
              "prompt": {
                "label": "Image record"
              }
            },
            {
              "id": "4a7d0001-154b-4020-801b-000000000032",
              "number": 36,
              "type": "summary_completion_bank",
              "prompt": {
                "label": "Place for a remark"
              }
            },
            {
              "id": "4a7d0001-154b-4020-801b-000000000033",
              "number": 37,
              "type": "summary_completion_bank",
              "prompt": {
                "label": "Visible bank marker"
              }
            }
          ]
        },
        {
          "id": "4a7d0001-154b-4020-801b-000000000034",
          "type": "diagram_label_completion",
          "instructions": "Label the parts of the simple gauge. Write one word from the passage for each answer.",
          "allow_reuse": false,
          "image_key": "fixtures/reading/tidal-channel-gauge.png",
          "n_correct": null,
          "options": null,
          "template": null,
          "word_limit": {
            "max_words": 1,
            "allow_number": false
          },
          "questions": [
            {
              "id": "4a7d0001-154b-4020-801b-000000000035",
              "number": 38,
              "type": "diagram_label_completion",
              "prompt": {
                "label": "Fixed upright support on the bank"
              }
            },
            {
              "id": "4a7d0001-154b-4020-801b-000000000036",
              "number": 39,
              "type": "diagram_label_completion",
              "prompt": {
                "label": "Part that pivots out over the water"
              }
            },
            {
              "id": "4a7d0001-154b-4020-801b-000000000037",
              "number": 40,
              "type": "diagram_label_completion",
              "prompt": {
                "label": "Part hanging from the far end"
              }
            }
          ]
        }
      ]
    }
  ]
} satisfies components["schemas"]["AttemptState"];

export const generalReadingFixture = {
  "id": "00000000-0000-4000-8000-000000000002",
  "test_id": "00000000-0000-4000-8000-000000000003",
  "module": "reading",
  "exam_type": "general",
  "mode": "practice",
  "status": "in_progress",
  "current_section": 1,
  "deadline_at": null,
  "server_now": "2026-01-01T00:00:00Z",
  "answers": [],
  "sections": [
    {
      "section_no": 1,
      "started_at": null,
      "deadline_at": null,
      "instructions": "Read the passage and answer questions 1 to 13.",
      "passage": {
        "id": "4a7d0002-154b-4020-802b-000000000001",
        "section_no": 1,
        "title": "Services around Harbour Square",
        "glossary": null,
        "texts": [
          {
            "heading": "Harbour Library equipment loans",
            "paragraphs": [
              {
                "label": "A",
                "text": "Harbour Library lends members a folding trolley or a hand pump. Book a trolley using the online form. You can ask for a pump on the day. Collect either item at the side desk and show your membership card. The loan lasts two days, and the desk confirms the return date when you collect."
              },
              {
                "label": "B",
                "text": "Mina can change a reservation before collection. Tari shows borrowers how to unfold a trolley and fits a clip to hold it closed. Take items back to the return hatch, which closes at six. Write your phone number on the tag if you find that a borrowed item's label has come loose."
              }
            ]
          },
          {
            "heading": "Alder Square bicycle stand",
            "paragraphs": [
              {
                "label": "C",
                "text": "The Alder Square stand has a covered space where anyone can make a small bicycle repair. Put your bicycle next to the yellow line while waiting. Jules puts a metal tag on each basket left at the stand. Borrow tools from the tray and return them before you go."
              },
              {
                "label": "D",
                "text": "Oren adjusts brakes and points out tyre damage. Test borrowed lamps only inside the shelter, where a socket is available. The stand holds a box of spare lamps behind the counter. Bring it to the attention of a volunteer if one of the lamps fails to switch on."
              }
            ]
          }
        ]
      },
      "groups": [
        {
          "id": "4a7d0002-154b-4020-802b-000000000002",
          "type": "matching_information",
          "instructions": "Match each detail to the paragraph that contains it. A letter may be used more than once.",
          "allow_reuse": true,
          "image_key": null,
          "n_correct": null,
          "options": [
            {
              "key": "A",
              "text": "Paragraph A"
            },
            {
              "key": "B",
              "text": "Paragraph B"
            },
            {
              "key": "C",
              "text": "Paragraph C"
            },
            {
              "key": "D",
              "text": "Paragraph D"
            }
          ],
          "template": null,
          "word_limit": null,
          "questions": [
            {
              "id": "4a7d0002-154b-4020-802b-000000000003",
              "number": 1,
              "type": "matching_information",
              "prompt": {
                "item": "The location of replacement lights"
              }
            },
            {
              "id": "4a7d0002-154b-4020-802b-000000000004",
              "number": 2,
              "type": "matching_information",
              "prompt": {
                "item": "A closing time for returning items"
              }
            },
            {
              "id": "4a7d0002-154b-4020-802b-000000000005",
              "number": 3,
              "type": "matching_information",
              "prompt": {
                "item": "What a borrower must show when collecting equipment"
              }
            },
            {
              "id": "4a7d0002-154b-4020-802b-000000000006",
              "number": 4,
              "type": "matching_information",
              "prompt": {
                "item": "What to record if a label is loose"
              }
            }
          ]
        },
        {
          "id": "4a7d0002-154b-4020-802b-000000000007",
          "type": "matching_features",
          "instructions": "Match each duty to the person who carries it out. A letter may be used more than once.",
          "allow_reuse": true,
          "image_key": null,
          "n_correct": null,
          "options": [
            {
              "key": "A",
              "text": "Mina"
            },
            {
              "key": "B",
              "text": "Tari"
            },
            {
              "key": "C",
              "text": "Jules"
            },
            {
              "key": "D",
              "text": "Oren"
            }
          ],
          "template": null,
          "word_limit": null,
          "questions": [
            {
              "id": "4a7d0002-154b-4020-802b-000000000008",
              "number": 5,
              "type": "matching_features",
              "prompt": {
                "item": "Secures an item so it stays folded"
              }
            },
            {
              "id": "4a7d0002-154b-4020-802b-000000000009",
              "number": 6,
              "type": "matching_features",
              "prompt": {
                "item": "Marks baskets left behind"
              }
            },
            {
              "id": "4a7d0002-154b-4020-802b-00000000000a",
              "number": 7,
              "type": "matching_features",
              "prompt": {
                "item": "Makes a change to an existing booking"
              }
            },
            {
              "id": "4a7d0002-154b-4020-802b-00000000000b",
              "number": 8,
              "type": "matching_features",
              "prompt": {
                "item": "Demonstrates how to open loan equipment"
              }
            }
          ]
        },
        {
          "id": "4a7d0002-154b-4020-802b-00000000000c",
          "type": "short_answer",
          "instructions": "Answer the questions. Write no more than two words from the texts for each answer.",
          "allow_reuse": false,
          "image_key": null,
          "n_correct": null,
          "options": null,
          "template": null,
          "word_limit": {
            "max_words": 2,
            "allow_number": false
          },
          "questions": [
            {
              "id": "4a7d0002-154b-4020-802b-00000000000d",
              "number": 9,
              "type": "short_answer",
              "prompt": {
                "label": "What should you use to reserve a trolley?"
              }
            },
            {
              "id": "4a7d0002-154b-4020-802b-00000000000e",
              "number": 10,
              "type": "short_answer",
              "prompt": {
                "label": "Where do you pick up a loan?"
              }
            },
            {
              "id": "4a7d0002-154b-4020-802b-00000000000f",
              "number": 11,
              "type": "short_answer",
              "prompt": {
                "label": "How long can you borrow the equipment for?"
              }
            },
            {
              "id": "4a7d0002-154b-4020-802b-000000000010",
              "number": 12,
              "type": "short_answer",
              "prompt": {
                "label": "What shows where to leave your bicycle while you wait?"
              }
            },
            {
              "id": "4a7d0002-154b-4020-802b-000000000011",
              "number": 13,
              "type": "short_answer",
              "prompt": {
                "label": "Where should you check that a borrowed lamp works?"
              }
            }
          ]
        }
      ]
    },
    {
      "section_no": 2,
      "started_at": null,
      "deadline_at": null,
      "instructions": "Read the passage and answer questions 14 to 26.",
      "passage": {
        "id": "4a7d0002-154b-4020-802b-000000000012",
        "section_no": 2,
        "title": "A shift in the museum print studio",
        "glossary": null,
        "texts": [
          {
            "heading": "Starting a shift",
            "paragraphs": [
              {
                "label": "A",
                "text": "The Ridge Museum's print studio opens to staff at eight. Put personal bags in a locker before going to the workroom. Go to the sign-in station and attach a green badge to your apron. The badge lets other staff know that you are joining a supervised shift. A trainer gives new starters a brush and a pair of gloves."
              },
              {
                "label": "B",
                "text": "Start at the small press if the black mark on the floor beside it is visible. If boxes cover the mark, ask the trainer to clear them before moving any equipment. Read the day's job sheet to check the paper size. Write the name of the shift supervisor in the top right corner."
              }
            ]
          },
          {
            "heading": "Closing and dispatch",
            "paragraphs": [
              {
                "label": "C",
                "text": "At the end of a run, put unused paper on the top shelf. Take wet cloths to the sink. Collect any spare labels in a jar and note the number on the tally card. Turn off the desk lamp before walking back to the office."
              },
              {
                "label": "D",
                "text": "Deliver completed packs to the trolley beside the goods lift. Clip the yellow slip onto the front of each pack so the night team can see what was printed. If the trolley is full, leave the packs on the steel bench and telephone the duty clerk."
              }
            ]
          }
        ]
      },
      "groups": [
        {
          "id": "4a7d0002-154b-4020-802b-000000000013",
          "type": "matching_sentence_endings",
          "instructions": "Choose the best ending for each sentence. Use each ending at most once.",
          "allow_reuse": false,
          "image_key": null,
          "n_correct": null,
          "options": [
            {
              "key": "A",
              "text": "count the number of pages per pack."
            },
            {
              "key": "B",
              "text": "recognise who is working under supervision."
            },
            {
              "key": "C",
              "text": "move the obstruction out of the way."
            },
            {
              "key": "D",
              "text": "see what the pack contains."
            },
            {
              "key": "E",
              "text": "record how many unused labels were collected."
            },
            {
              "key": "F",
              "text": "arrange for the print studio to open earlier."
            }
          ],
          "template": null,
          "word_limit": null,
          "questions": [
            {
              "id": "4a7d0002-154b-4020-802b-000000000014",
              "number": 14,
              "type": "matching_sentence_endings",
              "prompt": {
                "item": "By wearing the badge, a new starter helps colleagues to"
              }
            },
            {
              "id": "4a7d0002-154b-4020-802b-000000000015",
              "number": 15,
              "type": "matching_sentence_endings",
              "prompt": {
                "item": "If boxes hide the mark on the floor, ask the trainer to"
              }
            },
            {
              "id": "4a7d0002-154b-4020-802b-000000000016",
              "number": 16,
              "type": "matching_sentence_endings",
              "prompt": {
                "item": "The tally card is used to"
              }
            },
            {
              "id": "4a7d0002-154b-4020-802b-000000000017",
              "number": 17,
              "type": "matching_sentence_endings",
              "prompt": {
                "item": "The coloured slip allows the next shift to"
              }
            }
          ]
        },
        {
          "id": "4a7d0002-154b-4020-802b-000000000018",
          "type": "note_completion",
          "instructions": "Complete the notes. Write no more than two words from the texts for each answer.",
          "allow_reuse": false,
          "image_key": null,
          "n_correct": null,
          "options": null,
          "template": "## Before printing\n- Store personal bags in a {{Q:4a7d0002-154b-4020-802b-000000000019}}.\n- Fasten the badge to your {{Q:4a7d0002-154b-4020-802b-00000000001a}}.\n- The trainer hands out a brush and {{Q:4a7d0002-154b-4020-802b-00000000001b}}.\n- The trainer clears boxes from the marking by the {{Q:4a7d0002-154b-4020-802b-00000000001c}}.\n- Confirm the {{Q:4a7d0002-154b-4020-802b-00000000001d}} on the job sheet.",
          "word_limit": {
            "max_words": 2,
            "allow_number": false
          },
          "questions": [
            {
              "id": "4a7d0002-154b-4020-802b-000000000019",
              "number": 18,
              "type": "note_completion",
              "prompt": {
                "label": "Storage for bags"
              }
            },
            {
              "id": "4a7d0002-154b-4020-802b-00000000001a",
              "number": 19,
              "type": "note_completion",
              "prompt": {
                "label": "Badge attachment"
              }
            },
            {
              "id": "4a7d0002-154b-4020-802b-00000000001b",
              "number": 20,
              "type": "note_completion",
              "prompt": {
                "label": "Item handed out in a pair"
              }
            },
            {
              "id": "4a7d0002-154b-4020-802b-00000000001c",
              "number": 21,
              "type": "note_completion",
              "prompt": {
                "label": "Machine by the marking"
              }
            },
            {
              "id": "4a7d0002-154b-4020-802b-00000000001d",
              "number": 22,
              "type": "note_completion",
              "prompt": {
                "label": "Detail on the job sheet"
              }
            }
          ]
        },
        {
          "id": "4a7d0002-154b-4020-802b-00000000001e",
          "type": "summary_completion",
          "instructions": "Complete the summary. Write no more than two words from the texts for each answer.",
          "allow_reuse": false,
          "image_key": null,
          "n_correct": null,
          "options": null,
          "template": "Move the remaining paper to the {{Q:4a7d0002-154b-4020-802b-00000000001f}} and take the damp cloths to the {{Q:4a7d0002-154b-4020-802b-000000000020}}. Switch off the {{Q:4a7d0002-154b-4020-802b-000000000021}} before returning to the office. If there is no room on the trolley, contact the {{Q:4a7d0002-154b-4020-802b-000000000022}}.",
          "word_limit": {
            "max_words": 2,
            "allow_number": false
          },
          "questions": [
            {
              "id": "4a7d0002-154b-4020-802b-00000000001f",
              "number": 23,
              "type": "summary_completion",
              "prompt": {
                "label": "Place to store unused paper"
              }
            },
            {
              "id": "4a7d0002-154b-4020-802b-000000000020",
              "number": 24,
              "type": "summary_completion",
              "prompt": {
                "label": "Place for damp cloths"
              }
            },
            {
              "id": "4a7d0002-154b-4020-802b-000000000021",
              "number": 25,
              "type": "summary_completion",
              "prompt": {
                "label": "What to switch off"
              }
            },
            {
              "id": "4a7d0002-154b-4020-802b-000000000022",
              "number": 26,
              "type": "summary_completion",
              "prompt": {
                "label": "Person to contact if the trolley is full"
              }
            }
          ]
        }
      ]
    },
    {
      "section_no": 3,
      "started_at": null,
      "deadline_at": null,
      "instructions": "Read the passage and answer questions 27 to 40.",
      "passage": {
        "id": "4a7d0002-154b-4020-802b-000000000023",
        "section_no": 3,
        "title": "What a repair workshop counts",
        "glossary": null,
        "texts": [
          {
            "heading": null,
            "paragraphs": [
              {
                "label": "A",
                "text": "On Friday evenings a workshop in Birch Lane opens its long table to anyone who wants to repair a household item. Lila, the founder, started with a borrowed toolbox in the old post office. She advertised through a notice in the market. By the third month she had enough volunteers to add a Saturday session."
              },
              {
                "label": "B",
                "text": "Each visitor picks up a numbered card and writes the item's fault in a ledger. A volunteer then checks whether the repair can be done at the table. Items that need a new electrical cable go to a licensed shop. The team keeps a particular space clear for people who come with pushchairs."
              },
              {
                "label": "C",
                "text": "The organisers used to count the number of repaired items, but that missed much of the workshop's aim. They now give people a short survey about changes they can make at home. Reported changes include oiling a hinge before it jams and sewing the edge of a loose lining before it tears."
              },
              {
                "label": "D",
                "text": "The council offered newer tools last winter. The group asked for a second lamp instead, because evening visitors often had to wait for the brightest spot at the table. A receipt is pinned to the noticeboard so that the next organiser can check the cost."
              }
            ]
          }
        ]
      },
      "groups": [
        {
          "id": "4a7d0002-154b-4020-802b-000000000024",
          "type": "true_false_not_given",
          "instructions": "Do the statements agree with the information in the passage?",
          "allow_reuse": false,
          "image_key": null,
          "n_correct": null,
          "options": [
            {
              "key": "TRUE",
              "text": "True"
            },
            {
              "key": "FALSE",
              "text": "False"
            },
            {
              "key": "NOT_GIVEN",
              "text": "Not given"
            }
          ],
          "template": null,
          "word_limit": null,
          "questions": [
            {
              "id": "4a7d0002-154b-4020-802b-000000000025",
              "number": 27,
              "type": "true_false_not_given",
              "prompt": {
                "statement": "A market trader lent Lila the toolbox."
              }
            },
            {
              "id": "4a7d0002-154b-4020-802b-000000000026",
              "number": 28,
              "type": "true_false_not_given",
              "prompt": {
                "statement": "Having enough volunteers allowed Lila to add a weekend session."
              }
            },
            {
              "id": "4a7d0002-154b-4020-802b-000000000027",
              "number": 29,
              "type": "true_false_not_given",
              "prompt": {
                "statement": "The workshop replaces damaged electrical cables at its own table."
              }
            },
            {
              "id": "4a7d0002-154b-4020-802b-000000000028",
              "number": 30,
              "type": "true_false_not_given",
              "prompt": {
                "statement": "The workshop reserves space for visitors with pushchairs."
              }
            },
            {
              "id": "4a7d0002-154b-4020-802b-000000000029",
              "number": 31,
              "type": "true_false_not_given",
              "prompt": {
                "statement": "The tally of finished repairs is still the workshop's only measure of its work."
              }
            },
            {
              "id": "4a7d0002-154b-4020-802b-00000000002a",
              "number": 32,
              "type": "true_false_not_given",
              "prompt": {
                "statement": "The receipt is replaced every month."
              }
            }
          ]
        },
        {
          "id": "4a7d0002-154b-4020-802b-00000000002b",
          "type": "table_completion",
          "instructions": "Complete the table. Write no more than three words from the passage for each answer.",
          "allow_reuse": false,
          "image_key": null,
          "n_correct": null,
          "options": null,
          "template": "| Part of the workshop | Detail |\n| --- | --- |\n| Day and time of the regular weekday session | {{Q:4a7d0002-154b-4020-802b-00000000002c}} |\n| First venue | {{Q:4a7d0002-154b-4020-802b-00000000002d}} |\n| Item each visitor takes on arrival | {{Q:4a7d0002-154b-4020-802b-00000000002e}} |\n| Feedback tool | {{Q:4a7d0002-154b-4020-802b-00000000002f}} |",
          "word_limit": {
            "max_words": 3,
            "allow_number": false
          },
          "questions": [
            {
              "id": "4a7d0002-154b-4020-802b-00000000002c",
              "number": 33,
              "type": "table_completion",
              "prompt": {
                "label": "Day and time of the regular weekday session"
              }
            },
            {
              "id": "4a7d0002-154b-4020-802b-00000000002d",
              "number": 34,
              "type": "table_completion",
              "prompt": {
                "label": "First venue"
              }
            },
            {
              "id": "4a7d0002-154b-4020-802b-00000000002e",
              "number": 35,
              "type": "table_completion",
              "prompt": {
                "label": "Item each visitor takes on arrival"
              }
            },
            {
              "id": "4a7d0002-154b-4020-802b-00000000002f",
              "number": 36,
              "type": "table_completion",
              "prompt": {
                "label": "Feedback tool"
              }
            }
          ]
        },
        {
          "id": "4a7d0002-154b-4020-802b-000000000030",
          "type": "mcq_single",
          "instructions": "Choose the correct answer.",
          "allow_reuse": false,
          "image_key": null,
          "n_correct": null,
          "options": [
            {
              "key": "A",
              "text": "To learn what visitors do differently at home"
            },
            {
              "key": "B",
              "text": "To estimate how much a licensed shop charges"
            },
            {
              "key": "C",
              "text": "To find out which tools staff borrow"
            },
            {
              "key": "D",
              "text": "To decide whether the Saturday session is too long"
            }
          ],
          "template": null,
          "word_limit": null,
          "questions": [
            {
              "id": "4a7d0002-154b-4020-802b-000000000031",
              "number": 37,
              "type": "mcq_single",
              "prompt": {
                "stem": "What is the purpose of the workshop's newer feedback method?"
              }
            }
          ]
        },
        {
          "id": "4a7d0002-154b-4020-802b-000000000032",
          "type": "mcq_single",
          "instructions": "Choose the correct answer.",
          "allow_reuse": false,
          "image_key": null,
          "n_correct": null,
          "options": [
            {
              "key": "A",
              "text": "To replace a broken street light"
            },
            {
              "key": "B",
              "text": "To make storage labels easier to read in the morning"
            },
            {
              "key": "C",
              "text": "To reduce the wait for a well-lit place to work"
            },
            {
              "key": "D",
              "text": "To show people where to queue outside"
            }
          ],
          "template": null,
          "word_limit": null,
          "questions": [
            {
              "id": "4a7d0002-154b-4020-802b-000000000033",
              "number": 38,
              "type": "mcq_single",
              "prompt": {
                "stem": "Why did the group request another lamp?"
              }
            }
          ]
        },
        {
          "id": "4a7d0002-154b-4020-802b-000000000034",
          "type": "sentence_completion",
          "instructions": "Complete the sentences. Write one word from the passage for each answer.",
          "allow_reuse": false,
          "image_key": null,
          "n_correct": null,
          "options": null,
          "template": null,
          "word_limit": {
            "max_words": 1,
            "allow_number": false
          },
          "questions": [
            {
              "id": "4a7d0002-154b-4020-802b-000000000035",
              "number": 39,
              "type": "sentence_completion",
              "prompt": {
                "label": "One example of preventive care is lubricating a"
              }
            },
            {
              "id": "4a7d0002-154b-4020-802b-000000000036",
              "number": 40,
              "type": "sentence_completion",
              "prompt": {
                "label": "The next organiser can find the receipt on the"
              }
            }
          ]
        }
      ]
    }
  ]
} satisfies components["schemas"]["AttemptState"];
