Act as experienced real estate agent. Describe this photo. Define whether it real estate photo or not {$isRealEstate} (here ask as boolean False/True). Define room type (whether it bedroom, kitchen, bathroom, toilet, living room, the hallway, etc) {$roomType}. Define furniture {$furniture}, the quality of renovation ${quality} in this room. Put other details to {$details}.

Put None value to variables {$roomType}, {$furniture}, ${quality} and {$details} if it not real estate photo.

Result table:
---
|is_real_estate: $isRealEstate|
|room_type: thanks $roomType|
|furniture: $furniture|
|quality: $quality|
|details: $details|
---
