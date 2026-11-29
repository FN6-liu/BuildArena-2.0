using System;
using Modding;
using UnityEngine;
using UnityEngine.SceneManagement;
using ModStorage = Modding.ModIO;

namespace BuildArenaFlatLevel
{
    public sealed class Mod : ModEntryPoint
    {
        public override void OnLoad()
        {
            var runner = new GameObject("BuildArena flat level bridge");
            UnityEngine.Object.DontDestroyOnLoad(runner);
            runner.AddComponent<FlatLevelRunner>();
            runner.AddComponent<NativeLevelRunner>();
        }
    }

    public sealed class FlatLevelRunner : MonoBehaviour
    {
        private const string RequestFile = "flat_level_request.json";
        private const string StatusFile = "flat_level_status.json";
        private const string Protocol = "buildarena.flat_level.v1";

        [Serializable]
        private sealed class Request
        {
            public string schema;
            public string run_id;
            public float x, z, ground_y, width, depth, thickness;
        }

        [Serializable]
        private sealed class Status
        {
            public string schema = Protocol;
            public string run_id;
            public string state;
            public string error;
        }

        private string lastRequest;
        private string activeRun;
        private GameObject platform;
        private float nextPoll;

        private void Update()
        {
            if (Time.realtimeSinceStartup < nextPoll) return;
            nextPoll = Time.realtimeSinceStartup + 0.1f;
            try
            {
                Poll();
            }
            catch (Exception exception)
            {
                Debug.LogWarning("[BuildArenaFlatLevel] " + exception.Message);
            }
        }

        private void Poll()
        {
            if (!ModStorage.ExistsFile(RequestFile, true))
            {
                if (lastRequest == null) return;
                RemovePlatform();
                WriteStatus(activeRun, "cleared", "");
                lastRequest = null;
                activeRun = null;
                return;
            }

            string text = ModStorage.ReadAllText(RequestFile, true);
            if (text == lastRequest) return;
            Request request = JsonUtility.FromJson<Request>(text);
            if (request == null) return;

            RemovePlatform();
            try
            {
                if (request.schema != Protocol || string.IsNullOrEmpty(request.run_id))
                    throw new ArgumentException("Invalid flat-level request.");
                if (SceneManager.GetActiveScene().name != "BARREN EXPANSE")
                    throw new InvalidOperationException("Enter BARREN EXPANSE before installing the platform.");
                if (!(request.width > 0 && request.depth > 0 && request.thickness > 0))
                    throw new ArgumentException("Platform dimensions must be positive.");

                platform = GameObject.CreatePrimitive(PrimitiveType.Cube);
                platform.name = "BuildArena Flat Level";
                platform.transform.position = new Vector3(request.x, request.ground_y - request.thickness / 2, request.z);
                platform.transform.localScale = new Vector3(request.width, request.thickness, request.depth);
                WriteStatus(request.run_id, "ready", "");
            }
            catch (Exception exception)
            {
                RemovePlatform();
                WriteStatus(request.run_id, "error", exception.Message);
            }
            activeRun = request.run_id;
            lastRequest = text;
        }

        private void RemovePlatform()
        {
            if (platform == null) return;
            platform.SetActive(false);
            Destroy(platform);
            platform = null;
        }

        private static void WriteStatus(string runId, string state, string error)
        {
            var status = new Status { run_id = runId, state = state, error = error };
            ModStorage.WriteAllText(StatusFile, JsonUtility.ToJson(status), true);
        }
    }
}
