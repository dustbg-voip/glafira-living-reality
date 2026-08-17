"""
Γλαφυρά — Character Life Generator
Generates background stories and personalities for AI characters.

This module creates realistic character backgrounds including:
- Family relations
- Personal history
- Occupation details
- Personality traits
"""

import random
import json
from typing import Dict, List, Optional

# ============================================
# CHARACTER TEMPLATES
# ============================================

PERSONALITY_TRAITS = [
    "intelligent", "compassionate", "analytical", "creative",
    "practical", "ambitious", "empathetic", "thoughtful"
]

OCCUPATIONS = [
    "teacher", "engineer", "designer", "writer",
    "entrepreneur", "researcher", "consultant", "artist"
]

RELATION_TYPES = [
    "spouse", "child", "parent", "sibling",
    "colleague", "friend", "mentor"
]

# ============================================
# GENERATION FUNCTIONS
# ============================================

def generate_character_profile(
    age: int = 30,
    gender: str = "female",
    occupation: Optional[str] = None
) -> Dict:
    """
    Generate a complete character profile.
    
    Args:
        age: Character age (18-100)
        gender: Character gender
        occupation: Optional specific occupation
    
    Returns:
        Dictionary with character data
    """
    character = {
        "age": age,
        "gender": gender,
        "occupation": occupation or random.choice(OCCUPATIONS),
        "personality": random.sample(PERSONALITY_TRAITS, 3),
        "relations": generate_relations(age),
        "background": generate_background_story(age, occupation)
    }
    return character

def generate_relations(age: int) -> List[Dict]:
    """
    Generate family and social relations based on character age.
    
    Args:
        age: Character age
    
    Returns:
        List of relation dictionaries
    """
    relations = []
    # Generate age-appropriate relations
    if age >= 25:
        relations.append({
            "type": "spouse",
            "age": age + random.randint(-5, 5),
            "name": f"Partner_{random.randint(100, 999)}"
        })
    if age >= 28:
        relations.append({
            "type": "child",
            "age": random.randint(3, age - 25),
            "name": f"Child_{random.randint(100, 999)}"
        })
    return relations

def generate_background_story(age: int, occupation: Optional[str]) -> str:
    """
    Generate character background story.
    
    Args:
        age: Character age
        occupation: Character occupation
    
    Returns:
        Background story text
    """
    stories = [
        f"A {age}-year-old professional with experience in {occupation or 'various fields'}.",
        f"An educated individual with a passion for learning and personal growth.",
        f"A dedicated professional balancing career and family life."
    ]
    return random.choice(stories)

# ============================================
# MAIN
# ============================================

if __name__ == "__main__":
    # Example usage
    profile = generate_character_profile(age=30, gender="female")
    print(json.dumps(profile, indent=2, ensure_ascii=False))
