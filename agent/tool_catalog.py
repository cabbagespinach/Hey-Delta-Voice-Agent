"""Every tool the voice agent will have (PLAN steps 16-17c), with example phrasings.

The router (16a) embeds each tool's description plus these examples; the command classifier
(16b) uses all examples as its "this is a command" set. Tools not built yet are included so
routing is measured against the full final tool set. At runtime, descriptions for implemented
tools should come from the MCP server's tool list; the examples stay here.
"""

TOOLS: dict[str, dict] = {
    # --- tools MCP server (built) ---
    "get_datetime": {
        "description": "Get the current local date, time and day of the week.",
        "examples": ["what time is it", "what's today's date", "what day is it today",
                     "is it already noon", "what's the date tomorrow"],
    },
    "get_weather": {
        "description": "Get the current weather and forecast for a city.",
        "examples": ["what's the weather like", "will it rain tomorrow", "how hot is it outside",
                     "do I need an umbrella today", "weather forecast for Cebu on Friday",
                     "is it going to be sunny this weekend"],
    },
    "set_timer": {
        "description": "Start a countdown timer.",
        "examples": ["set a timer for ten minutes", "start a 30 second timer", "timer for one hour",
                     "set a pasta timer for twelve minutes", "count down five minutes"],
    },
    "list_timers": {
        "description": "List the running timers and how much time is left on each.",
        "examples": ["how much time is left on my timer", "what timers do I have",
                     "how long until the pasta timer goes off", "check my timers"],
    },
    "cancel_timer": {
        "description": "Cancel a running timer.",
        "examples": ["cancel the timer", "stop the pasta timer", "delete all timers",
                     "never mind the timer", "turn off the countdown"],
    },
    "add_note": {
        "description": "Save a short note, e.g. a shopping item or an idea.",
        "examples": ["make a note to buy eggs", "note that the wifi password is on the router",
                     "add milk to my list", "write this down: call the dentist", "remember that I parked on level 3"],
    },
    "read_notes": {
        "description": "Read back the most recent saved notes.",
        "examples": ["read my notes", "what's on my list", "what did I note down",
                     "read me my shopping list", "what notes do I have"],
    },
    "set_reminder": {
        "description": "Set a reminder that will be announced at a given time.",
        "examples": ["remind me to take out the trash at 8", "remind me in 20 minutes to check the oven",
                     "set a reminder for my meeting tomorrow at 9", "don't let me forget to call mom tonight"],
    },
    "list_reminders": {
        "description": "List upcoming reminders.",
        "examples": ["what are my reminders", "do I have any reminders today", "list my reminders",
                     "what did you need to remind me about"],
    },
    "cancel_reminder": {
        "description": "Cancel an upcoming reminder.",
        "examples": ["cancel the trash reminder", "delete my reminders", "remove the reminder about mom",
                     "I don't need that reminder anymore"],
    },
    "system_status": {
        "description": "Report the device's health: CPU temperature, load, memory, disk space, uptime and Wi-Fi network.",
        "examples": ["how's the system doing", "what's the CPU temperature", "are you overheating",
                     "how much memory is free", "which wifi are you on", "check your status"],
    },
    "web_search": {
        "description": "Search the web for current information (news, facts, prices, anything not known offline).",
        "examples": ["search the web for the latest news", "look up the price of a Raspberry Pi 5",
                     "who won the game last night", "find out when the mall closes",
                     "google the population of Japan"],
    },
    "play_music": {
        "description": "Play music from YouTube Music by artist, song, album or genre, or popular songs.",
        "examples": ["play some music", "play Taylor Swift", "put on some jazz", "I want to listen to Love Story",
                     "play something relaxing", "shuffle my songs", "play music by Ben and Ben"],
    },
    "media_control": {
        "description": "Pause, resume, skip to the next or previous song, or stop the music.",
        "examples": ["pause the music", "resume", "next song", "skip this one", "go back to the previous song",
                     "stop the music", "play it again from where it stopped"],
    },
    "now_playing": {
        "description": "Say which song is playing right now.",
        "examples": ["what song is this", "who sings this", "what's playing", "what's the name of this track"],
    },
    "set_alarm": {
        "description": "Set an alarm that rings through the speaker at a given time.",
        "examples": ["set an alarm for 6 am", "wake me up at 7:30 tomorrow", "alarm at 5:45",
                     "I need to wake up at six", "set a work alarm for 8 in the morning"],
    },
    "list_alarms": {
        "description": "List the alarms that are set.",
        "examples": ["what alarms do I have", "is my alarm set for tomorrow", "when is my alarm",
                     "check my alarms"],
    },
    "cancel_alarm": {
        "description": "Cancel an alarm that is set for later.",
        "examples": ["cancel my 6 am alarm", "delete all alarms", "turn off tomorrow's alarm",
                     "I don't need the work alarm"],
    },
    "stop_alarm": {
        "description": "Stop the alarm that is ringing right now.",
        "examples": ["stop the alarm", "turn that alarm off", "okay I'm awake", "shut off the ringing",
                     "stop ringing"],
    },
    # --- tools MCP server: smart home (simulated) ---
    "set_lights": {
        "description": "Turn the lights on or off in a room or the whole house.",
        "examples": ["turn on the lights", "switch off the bedroom light", "lights off", "turn on the kitchen lights",
                     "it's too dark in here", "turn off all the lights"],
    },
    "set_light_color": {
        "description": "Change the color of the lights.",
        "examples": ["make the lights blue", "change the bedroom light to red", "set the lights to warm white",
                     "turn the living room purple", "I want pink lights"],
    },
    "set_temperature": {
        "description": "Set the air conditioner or thermostat temperature, or make it warmer or cooler.",
        "examples": ["set the temperature to 24", "make it cooler", "turn the aircon down two degrees",
                     "it's too hot in here", "warm it up a bit", "set the AC to 22"],
    },
    "home_status": {
        "description": "Report which lights are on, their colors, and the thermostat temperature.",
        "examples": ["are the lights on", "is the bedroom light still on", "what's the thermostat set to",
                     "what's the AC temperature", "which lights are on"],
    },
    # --- tools MCP server: volume ---
    "set_volume": {
        "description": "Change the speaker volume.",
        "examples": ["turn the volume up", "volume to 50 percent", "speak louder", "lower your voice",
                     "make it quieter"],
    },
    "mute": {
        "description": "Mute or unmute the speaker.",
        "examples": ["mute", "unmute yourself", "be quiet for now", "turn the sound back on"],
    },
    # --- tools MCP server: places and preferences ---
    "find_places": {
        "description": "Find restaurants, shops and other places near a location, with ratings and whether they're open now.",
        "examples": ["find a ramen place near Imus", "where can I get coffee nearby", "any good pizza around here",
                     "is there a pharmacy open near me", "recommend a restaurant in Tagaytay",
                     "where's the nearest hardware store"],
    },
    "remember_preference": {
        "description": "Save a lasting preference the user stated, so it's used from now on.",
        "examples": ["remember that I like OPM", "I prefer the aircon at 23 degrees",
                     "my favorite artist is Ben and Ben", "call me Jay from now on", "keep in mind that I'm vegetarian"],
    },
    "list_preferences": {
        "description": "Say which preferences about the user are saved.",
        "examples": ["what do you know about me", "what are my preferences", "what have you remembered about me"],
    },
    "forget_preference": {
        "description": "Delete a saved preference.",
        "examples": ["forget that I like jazz", "delete my music preference", "forget everything about me",
                     "I don't like OPM anymore"],
    },
    # --- Google (need OAuth) ---
    "calendar_list_events": {
        "description": "List events on the user's Google Calendar for a day or range.",
        "examples": ["what's on my calendar today", "do I have meetings tomorrow", "what's my schedule this week",
                     "am I free on Friday afternoon", "when is my next appointment"],
    },
    "calendar_create_event": {
        "description": "Create an event on the user's Google Calendar.",
        "examples": ["add a meeting on Friday at 3", "schedule lunch with Ana tomorrow at noon",
                     "put the dentist appointment on my calendar", "book a call next Monday at 10"],
    },
    "gmail_unread_summary": {
        "description": "Summarize the latest unread emails: sender and subject.",
        "examples": ["do I have new emails", "check my inbox", "any unread mail",
                     "who emailed me today", "what's new in my email"],
    },
    "gmail_read_email": {
        "description": "Read one email out loud.",
        "examples": ["read the first email", "read me the email from my professor", "what does that email say",
                     "open the latest message"],
    },
    # --- Phone via Bluetooth (need the Pi + phone) ---
    "call": {
        "description": "Call a contact or phone number through the paired phone.",
        "examples": ["call mom", "phone the office", "dial 0917 123 4567", "give Ana a call", "ring my brother"],
    },
    "send_text": {
        "description": "Send a text message (SMS) to a contact through the paired phone.",
        "examples": ["text Ana that I'm running late", "send a message to mom saying I'm home",
                     "tell Marco by SMS I'll be there at 6", "message my sister happy birthday"],
    },
    # --- Agent process (Pipecat functions) ---
    "deactivate": {
        "description": "Turn the assistant off; it then only listens for the wake word.",
        "examples": ["go to sleep", "deactivate", "stop listening", "turn yourself off", "goodbye, that's all",
                     "you can rest now"],
    },
    "start_task": {
        "description": "Start a complex multi-step task in the background, e.g. building a website, writing a program, or researching a topic.",
        "examples": ["build me a website about my cat", "write a python script that renames my photos",
                     "make a landing page for my cafe", "research electric cars and send me a summary",
                     "create a small game", "analyze this CSV and make a chart",
                     "create an itinerary for a seven day trip and put it in a text file",
                     "put it in a txt file", "save it to a file", "write it in a document",
                     "create a document", "create a text file", "create a file with a list of",
                     "create a website for my business", "create a simple website for my cat cafe",
                     "create a travel plan", "create a schedule", "create a budget spreadsheet",
                     "create a resume", "create a presentation", "create a report", "create a quiz",
                     "create a program", "create an app", "create a recipe book", "create a study plan",
                     "make a packing list and save it", "write a story and save it as a file",
                     "generate a file", "make me a page", "write code for"],
    },
    "task_status": {
        "description": "Report the progress of the running background task.",
        "examples": ["how's the website going", "is the task done yet", "what's the progress",
                     "how far along are you"],
    },
    "cancel_task": {
        "description": "Cancel a running background task.",
        "examples": ["cancel the task", "stop building the website", "abort that job", "forget the website",
                     "cancel the presentation"],
    },
    "restart_task": {
        "description": "Restart a background task with a change, after the user agreed to restart it.",
        "examples": ["yes, restart it", "yes please restart the website with that", "restart the build",
                     "yes, restart the presentation"],
    },
}
