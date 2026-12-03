import os

# Tests never start a Hermes run on their own: no automatic taste summary.
os.environ['EQA_TASTE_AUTO'] = '0'
